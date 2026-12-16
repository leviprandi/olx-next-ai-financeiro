"""Fluxo por pedido: identidade -> interpretação -> recuperação -> verificação ->
(investigação) -> autorização -> decisão -> saída. Qualquer falha termina em estado seguro."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import (
    Action,
    DecisionReason,
    DecisionResult,
    EvaluationReferences,
    PredictionRow,
)
from olx_finance.contracts.request import IdentityStatus, Request
from olx_finance.contracts.retrieval import PaymentRetrieval, RetrievalResult
from olx_finance.contracts.tools import FinancialTools
from olx_finance.contracts.verification import IdentificationResult
from olx_finance.data.tools import BoundFinancialTools
from olx_finance.output.templates import (
    OutputViolation,
    PaymentFacts,
    draft,
    to_row,
    validate_draft,
)
from olx_finance.policy.authorization import CandidateAuthorizer
from olx_finance.policy.clues import Clues, extract_clues
from olx_finance.policy.decision import decide, safe_escalation, technical_failure
from olx_finance.policy.directory import OrgDirectory, PolicyConfig
from olx_finance.policy.mode import OperationalMode, resolve_mode
from olx_finance.policy.verifier import DeterministicVerifier, VerificationError

from .inference import InferenceBackend
from .interpretation import InterpretationFailure, Interpreter
from .investigation import (
    DeterministicRouter,
    InvestigationReport,
    Investigator,
    is_grounded,
)
from .limits import AgentLimits
from .openrouter import OpenRouterBackend

log = logging.getLogger(__name__)


@dataclass
class AuditRecord:
    """Evidência restrita por pedido; sem texto do pedido nem dados financeiros."""

    request_id: str
    path: str = "fast"
    identification: str | None = None
    action: str | None = None
    reason: str | None = None
    interpretation_attempts: int = 0
    repairs: tuple[str, ...] = ()
    tool_calls: tuple[str, ...] = ()
    investigation_stop: str | None = None
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    failure: str | None = None
    notes: list[str] = field(default_factory=list)
    coverage: list[dict] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    mode: str | None = None
    inference_usage: list[dict] = field(default_factory=list)
    investigation_enabled: bool = True


@dataclass(frozen=True)
class Processed:
    row: PredictionRow
    decision: DecisionResult
    audit: AuditRecord


class AgentPipeline:
    def __init__(
        self,
        *,
        backend: InferenceBackend,
        retrieval: PaymentRetrieval,
        tools: FinancialTools | None = None,
        tools_factory: Callable[..., BoundFinancialTools] | None = None,
        file_name: Callable[[str], str] | None = None,
        directory: OrgDirectory,
        limits: AgentLimits | None = None,
        config: PolicyConfig | None = None,
        router: DeterministicRouter | None = None,
        mode: OperationalMode | str | None = None,
        investigation_enabled: bool = True,
    ) -> None:
        self.mode = resolve_mode(mode)
        self.investigation_enabled = investigation_enabled
        self.backend = backend
        self.limits = limits or AgentLimits()
        self.interpreter = Interpreter(
            backend, max_corrections=self.limits.interpretation_corrections
        )
        self.retrieval = retrieval
        self.file_name = file_name
        self.directory = directory
        self.verifier = DeterministicVerifier(directory)
        self.authorizer = CandidateAuthorizer(directory, self.verifier, config)
        self.investigator = Investigator(
            backend, tools, self.authorizer, self.verifier, self.limits, router, tools_factory
        )

    # ------------------------------------------------------------------------------
    def process(
        self,
        request: Request,
        *,
        interpretation: InterpretedRequest | None = None,
        on_interpreted: Callable[[InterpretedRequest], None] | None = None,
    ) -> Processed:
        started = time.perf_counter()
        native = isinstance(self.backend, OpenRouterBackend)
        metric_start = len(self.backend.metrics) if native else 0
        if native:
            self.backend.begin_request(request.request_id)
        audit = AuditRecord(
            request.request_id,
            mode=resolve_mode(self.mode).value,
            investigation_enabled=self.investigation_enabled,
        )
        decision, facts, clues, retrieval = self._decide(
            request, interpretation, audit, on_interpreted
        )
        if retrieval is not None:
            audit.coverage = [item.model_dump(mode="json") for item in retrieval.coverage]
            audit.evidence.update(
                snapshot=retrieval.snapshot,
                issues=[item.model_dump(mode="json") for item in retrieval.issues],
                candidates={
                    item.candidate_id: [via.occurrence_id for via in item.occurrences]
                    for item in retrieval.candidates
                },
            )
        row, decision = self._render(decision, facts, clues, retrieval, audit)
        if native:
            audit.inference_usage = self.backend.metrics[metric_start:]
        audit.action, audit.reason = decision.action.value, decision.reason.value
        audit.seconds += time.perf_counter() - started
        return Processed(row, decision, audit)

    def interpret(self, request: Request, audit: AuditRecord) -> InterpretedRequest:
        outcome = self.interpreter.interpret(request.text)
        audit.interpretation_attempts = outcome.attempts
        audit.repairs = outcome.repairs
        audit.prompt_tokens += outcome.prompt_tokens
        audit.output_tokens += outcome.output_tokens
        if outcome.dropped:
            raise InterpretationFailure("indício rejeitado após correção")
        return outcome.interpretation

    def _decide(self, request, interpretation, audit, on_interpreted=None):
        clues: Clues | None = None
        retrieval: RetrievalResult | None = None
        facts: PaymentFacts | None = None
        if request.requester.identity_status != IdentityStatus.RESOLVED:
            audit.identification = "identidade_invalida_sem_inferencia"
            return (
                safe_escalation(request.request_id, DecisionReason.INVALID_IDENTITY),
                None,
                None,
                None,
            )
        try:
            if interpretation is None:
                interpretation = self.interpret(request, audit)
                if on_interpreted is not None:
                    on_interpreted(interpretation)
            clues = extract_clues(interpretation, request.requester.reference_at)
            retrieval = self.retrieval.retrieve(request, interpretation)
            identification = self.verifier.verify(request, interpretation, retrieval)
            auths = self.investigator.authorizations(
                request, retrieval, identification.plausible_candidate_ids
            )
            prior = decide(
                request, interpretation, identification, retrieval, auths, mode=self.mode
            )
            report = None
            if (
                self.investigation_enabled
                and not is_grounded(identification, auths)
                and self.investigator.has_useful_operation(
                    request, interpretation, retrieval, identification
                )
            ):
                audit.path = "investigation"
                audit.evidence["acao_antes_da_investigacao"] = prior.action.value
                audit.evidence["motivo_antes_da_investigacao"] = prior.reason.value
                retrieval, identification, report = self.investigator.run(
                    request, interpretation, retrieval, identification
                )
                self._note(audit, report)
                audit.evidence["turnos_com_progresso"] = report.progress_turns
                auths = self.investigator.authorizations(
                    request, retrieval, identification.plausible_candidate_ids
                )
            audit.identification = identification.status.value
            audit.evidence.update(
                plausible=identification.plausible_candidate_ids,
                proven_boundary=identification.proven_boundary,
                selected_occurrence=identification.selected_occurrence_id,
                effective_center=identification.effective_center.model_dump(mode="json"),
                gaps=identification.gap_ids,
                hipoteses_investigaveis=tuple(lead.reason.value for lead in identification.leads),
                conflicts=identification.conflict_ids,
                authorizations={key: value.model_dump(mode="json") for key, value in auths.items()},
            )
            decision = (
                prior
                if report is None
                else decide(
                    request, interpretation, identification, retrieval, auths, mode=self.mode
                )
            )
            if report and (report.failure or report.material_unverified):
                if report.material_unverified or decision.action == Action.SEND:
                    decision = technical_failure(request.request_id)
                if prior.action != Action.CLARIFY or decision.action != Action.CLARIFY:
                    audit.failure = report.failure or "evidencia_investigativa_incompleta"
            if self.file_name and decision.references.file:
                decision = decision.model_copy(
                    update={
                        "references": EvaluationReferences(
                            protocols=decision.references.protocols,
                            file=self.file_name(decision.references.file),
                        ),
                    }
                )
            facts = self._facts(decision, identification, retrieval)
            return decision, facts, clues, retrieval
        except VerificationError as error:
            audit.failure = type(error).__name__
            return self._failure(request, error.reason), None, clues, retrieval
        except InterpretationFailure:
            audit.failure = "InterpretationFailure"
        except Exception as error:  # noqa: BLE001 - falha sistêmica registrada, nunca mascarada
            audit.failure = type(error).__name__
            log.warning("falha técnica no pedido: %s", type(error).__name__)
        return technical_failure(request.request_id), None, clues, retrieval

    @staticmethod
    def _failure(request: Request, reason: DecisionReason) -> DecisionResult:
        return safe_escalation(request.request_id, reason)

    @staticmethod
    def _note(audit: AuditRecord, report: InvestigationReport) -> None:
        audit.tool_calls = tuple(report.tool_calls)
        audit.investigation_stop = report.stop_reason
        audit.evidence["turnos_investigativos"] = report.turns
        audit.evidence["tentativas_investigativas"] = report.attempts
        audit.evidence["tentativas_rejeitadas"] = report.rejected
        audit.evidence["turnos_nativos"] = report.turn_details
        audit.evidence["falha_investigativa"] = report.failure
        audit.prompt_tokens += report.prompt_tokens
        audit.output_tokens += report.output_tokens

    def _facts(
        self,
        decision: DecisionResult,
        identification: IdentificationResult,
        retrieval: RetrievalResult,
    ) -> PaymentFacts | None:
        if decision.action != Action.SEND:
            return None
        candidate = next(
            c
            for c in retrieval.candidates
            if c.candidate_id == identification.selected_candidate_id
        )
        via = next(
            item
            for item in candidate.occurrences
            if item.occurrence_id == identification.selected_occurrence_id
        )
        supplier_id = via.supplier_id.value
        name = self.directory.supplier_name(supplier_id)
        if not name:
            raise VerificationError(DecisionReason.QUALITY, "nome de fornecedor indeterminado")
        return PaymentFacts(name, via.payment_date.value, via.amount_cents.value)

    def _render(
        self, decision, facts, clues, retrieval, audit
    ) -> tuple[PredictionRow, DecisionResult]:
        clues = clues or Clues()
        forbidden = self._forbidden(decision, retrieval)
        if decision.references.file:
            forbidden.append(decision.references.file)
        try:
            text = draft(decision, facts, clues)
            validate_draft(text, decision, forbidden=forbidden, facts=facts)
            return to_row(decision, text), decision
        except (OutputViolation, ValueError) as error:
            audit.failure = f"saida_rejeitada:{type(error).__name__}"
            safe = technical_failure(decision.request_id)
            text = draft(safe, None, clues)
            return to_row(safe, text), safe

    @staticmethod
    def _forbidden(decision: DecisionResult, retrieval: RetrievalResult | None) -> list[str]:
        """Referências internas que jamais podem aparecer no rascunho ao solicitante."""
        if retrieval is None:
            return []
        tokens: list[str] = []
        for candidate in retrieval.candidates:
            if candidate.protocol:
                tokens.append(candidate.protocol)
            for occurrence in candidate.occurrences:
                tokens.append(occurrence.source.file_id)
        return tokens
