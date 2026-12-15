"""Investigation Path: roteador objetivo, ferramentas restritas e portão de exposição.

O LLM só *propõe* uma chamada de um catálogo fechado; o backend decide se é permitida,
valida cada argumento contra os indícios do pedido, injeta identidade e escopo, executa a
consulta somente leitura, mantém o resultado completo internamente e devolve ao modelo
apenas resumos autorizados e minimizados (Gate 1, D21). O resultado final nunca depende de
texto produzido pelo modelo.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import AuthorizationStatus
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import (
    CoverageStatus,
    IssueKind,
    PaymentCandidate,
    RetrievalResult,
)
from olx_finance.contracts.tools import (
    ARGUMENT_MODELS,
    AuthorizedSummary,
    FinancialTools,
    GapArgs,
    InternalToolResult,
    InvestigationBudget,
    InvestigationOpportunity,
    LLMSummary,
    OccurrenceArgs,
    PaymentSearchArgs,
    SupplierArgs,
    ToolContext,
    ToolName,
    project_tool_view,
)
from olx_finance.contracts.verification import (
    IdentificationResult,
    IdentificationStatus,
    InvestigationReason,
)
from olx_finance.data.tools import BoundFinancialTools
from olx_finance.policy.authorization import CandidateAuthorizer
from olx_finance.policy.clues import Clues, extract_clues, protocol_key
from olx_finance.policy.verifier import (
    DeterministicVerifier,
    VerificationError,
    _Defect,
    select_via,
)

from .inference import InferenceBackend, InferenceError
from .limits import AgentLimits
from .temporal import normalize_token

OPERATION_FOR = {
    InvestigationReason.SUPPLIER_HYPOTHESES: ToolName.RESOLVE_SUPPLIER,
    InvestigationReason.STRUCTURED_MATCH_CONFLICT: ToolName.SEARCH_PAYMENTS,
    InvestigationReason.OCCURRENCE_DISAGREEMENT: ToolName.LOOKUP_OCCURRENCES,
    InvestigationReason.RELEVANT_COVERAGE_GAP: ToolName.LOOKUP_GAPS,
}
STOP = "encerrar"
PROMPT_VERSION = "2-inv-1"
SYSTEM_PROMPT = """Você investiga um pedido de comprovante com ferramentas restritas.
Escolha UMA operação entre as oportunidades listadas, ou "encerrar". Argumentos só podem usar
os argumentos sugeridos pelo backend (copie o objeto args) ou literais/referências autorizados.
Se a oportunidade tem argumentos sugeridos, use-os. Não decida ações nem permissões.
Resposta: {"tool":"<operacao>","args":{...}}. Operações e argumentos:
resolver_fornecedor {"mention"}; buscar_pagamentos {"protocol","supplier_ref","from_date","to_date",
"min_cents","max_cents"}; consultar_ocorrencias {"candidate_ref"}; consultar_lacunas {"hypothesis_ref"}."""


class Proposal:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "tool": {"enum": [*[t.value for t in ToolName], STOP]},
            "args": {
                "type": "object",
                "properties": {
                    field: {"type": "integer" if field in ("min_cents", "max_cents") else "string"}
                    for model in ARGUMENT_MODELS.values()
                    for field in model.model_fields
                },
                "additionalProperties": False,
            },
        },
        "required": ["tool"],
    }


class DeterministicRouter:
    """D07: só investiga com motivo comprovado, operação útil/permitida e orçamento."""

    def choose(
        self,
        identification: IdentificationResult,
        *,
        permitted_opportunities: tuple[InvestigationOpportunity, ...],
        budget: InvestigationBudget,
        decision_grounded: bool,
    ) -> InvestigationOpportunity | None:
        if decision_grounded or not permitted_opportunities:
            return None
        if (
            budget.turns_left == 0
            or budget.attempts_left == 0
            or budget.consecutive_no_progress >= 2
        ):
            return None
        return permitted_opportunities[0]


@dataclass
class InvestigationReport:
    turns: int = 0
    attempts: int = 0
    rejected: int = 0
    progress_turns: int = 0
    tool_calls: list[str] = field(default_factory=list)
    stop_reason: str = "sem_oportunidade"
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass
class _State:
    interpretation: InterpretedRequest
    retrieval: RetrievalResult
    identification: IdentificationResult
    candidate_refs: dict[str, str] = field(default_factory=dict)
    supplier_refs: dict[str, str] = field(default_factory=dict)
    gap_refs: dict[str, str] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    view: tuple[LLMSummary, ...] = ()
    bound_tools: BoundFinancialTools | None = None
    next_candidate_ref: int = 1


def merge_retrieval(
    base: RetrievalResult, result: InternalToolResult, candidate_id: str | None
) -> RetrievalResult:
    """Une o retorno interno ao conjunto completo; qualquer incoerência levanta ValueError."""
    if any(item.required for item in result.coverage):
        raise ValueError("ferramenta não pode certificar consulta obrigatória")
    candidates = {c.candidate_id: c for c in base.candidates}
    for incoming in result.candidates:
        existing = candidates.get(incoming.candidate_id)
        if existing is not None:
            if existing.protocol != incoming.protocol:
                raise ValueError("protocolo divergente no mesmo candidato")
            via_by_id = {o.occurrence_id: o for o in existing.occurrences}
            if any(
                o.occurrence_id in via_by_id and via_by_id[o.occurrence_id] != o
                for o in incoming.occurrences
            ):
                raise ValueError("ocorrência divergente no mesmo snapshot")
            extra = tuple(o for o in incoming.occurrences if o.occurrence_id not in via_by_id)
            issues = tuple(dict.fromkeys((*existing.issue_ids, *incoming.issue_ids)))
            incoming = existing.model_copy(
                update={"occurrences": (*existing.occurrences, *extra), "issue_ids": issues}
            )
        candidates[incoming.candidate_id] = incoming
    if candidate_id is not None and result.occurrences and candidate_id in candidates:
        base_c = candidates[candidate_id]
        via_by_id = {o.occurrence_id: o for o in base_c.occurrences}
        if any(
            o.occurrence_id in via_by_id and via_by_id[o.occurrence_id] != o
            for o in result.occurrences
        ):
            raise ValueError("ocorrência divergente no mesmo snapshot")
        extra = tuple(o for o in result.occurrences if o.occurrence_id not in via_by_id)
        candidates[candidate_id] = base_c.model_copy(
            update={"occurrences": (*base_c.occurrences, *extra)}
        )
    issues = {i.issue_id: i for i in base.issues}
    for issue in result.issues:
        if issue.issue_id in issues and issues[issue.issue_id] != issue:
            raise ValueError("defeito divergente no mesmo snapshot")
        issues[issue.issue_id] = issue
    merged = RetrievalResult(
        request_id=base.request_id,
        snapshot=base.snapshot,
        candidates=tuple(candidates.values()),
        issues=tuple(issues.values()),
        coverage=(*base.coverage, *result.coverage),
    )
    for candidate in merged.candidates:  # revalida modelos copiados (invariantes do contrato)
        PaymentCandidate.model_validate(candidate.model_dump())
    return merged


def is_grounded(identification: IdentificationResult, authorizations: dict[str, Any]) -> bool:
    """Decisão já fundamentada: investigar não pode mudar a conclusão (D07)."""
    status = identification.status
    if status == IdentificationStatus.CONCLUSIVE_ABSENCE:
        return True
    if status == IdentificationStatus.INSUFFICIENT_INFORMATION:
        return not identification.leads
    disagreement = any(
        lead.reason == InvestigationReason.OCCURRENCE_DISAGREEMENT for lead in identification.leads
    )
    if status == IdentificationStatus.IDENTIFIED:
        auth = authorizations.get(identification.selected_candidate_id)
        return (
            auth is not None
            and auth.status != AuthorizationStatus.INDETERMINATE
            and not disagreement
        )
    if status == IdentificationStatus.AMBIGUOUS and identification.proven_boundary:
        return all(
            (a := authorizations.get(i)) is not None and a.status == AuthorizationStatus.DENIED
            for i in identification.plausible_candidate_ids
        )
    return False


class Investigator:
    def __init__(
        self,
        backend: InferenceBackend,
        tools: FinancialTools | None,
        authorizer: CandidateAuthorizer,
        verifier: DeterministicVerifier,
        limits: AgentLimits,
        router: DeterministicRouter | None = None,
        tools_factory: Callable[..., BoundFinancialTools] | None = None,
    ) -> None:
        self.backend, self.tools = backend, tools
        self.tools_factory = tools_factory
        self.authorizer, self.verifier, self.limits = authorizer, verifier, limits
        self.router = router or DeterministicRouter()

    # ------------------------------------------------------------------------------
    def authorizations(self, request: Request, retrieval: RetrievalResult, ids: Sequence[str]):
        by_id = {c.candidate_id: c for c in retrieval.candidates}
        return {i: self.authorizer.authorize(request, by_id[i], retrieval) for i in ids}

    def run(
        self,
        request: Request,
        interpretation: InterpretedRequest,
        retrieval: RetrievalResult,
        identification: IdentificationResult,
    ) -> tuple[RetrievalResult, IdentificationResult, InvestigationReport]:
        report = InvestigationReport()
        clues = extract_clues(interpretation, request.requester.reference_at)
        state = _State(interpretation, retrieval, identification)
        if self.tools_factory:
            state.bound_tools = self.tools_factory(request, interpretation, retrieval)
        self._expose(request, state, retrieval.candidates)
        budget = {"turns": self.limits.investigation_turns, "attempts": self.limits.tool_attempts}
        idle = 0
        while True:
            auths = self.authorizations(
                request, state.retrieval, state.identification.plausible_candidate_ids
            )
            opportunities = self._opportunities(state, clues)
            choice = self.router.choose(
                state.identification,
                permitted_opportunities=opportunities,
                budget=InvestigationBudget(
                    turns_left=budget["turns"],
                    attempts_left=budget["attempts"],
                    consecutive_no_progress=idle,
                ),
                decision_grounded=is_grounded(state.identification, auths),
            )
            if choice is None:
                report.stop_reason = self._stop_reason(state, auths, opportunities, budget, idle)
                break
            budget["turns"] -= 1
            report.turns += 1
            proposal = self._ask_model(request, interpretation, clues, state, opportunities, report)
            if proposal is None or proposal[0] == STOP:
                report.stop_reason = "modelo_encerrou" if proposal else "proposta_invalida"
                if proposal is None:
                    budget["attempts"] -= 1
                    report.attempts += 1
                    report.rejected += 1
                    idle += 1
                    continue
                break
            budget["attempts"] -= 1
            report.attempts += 1
            before = self._signature(state.identification)
            try:
                self._execute(request, clues, state, opportunities, proposal, report)
            except ValueError, ValidationError, VerificationError, _Defect:
                report.rejected += 1
            after = self._signature(state.identification)
            if before == after:
                idle += 1
            else:
                idle = 0
                report.progress_turns += 1
        return state.retrieval, state.identification, report

    # ------------------------------------------------------------------------------
    @staticmethod
    def _signature(identification: IdentificationResult):
        return (
            identification.status,
            identification.plausible_candidate_ids,
            identification.selected_occurrence_id,
            identification.leads,
            identification.gap_ids,
            identification.conflict_ids,
        )

    @staticmethod
    def _stop_reason(state, auths, opportunities, budget, idle) -> str:
        if is_grounded(state.identification, auths):
            return "decisao_fundamentada"
        if not opportunities:
            return "sem_oportunidade"
        if budget["turns"] == 0 or budget["attempts"] == 0:
            return "orcamento_esgotado"
        return "sem_progresso" if idle >= 2 else "sem_oportunidade"

    def _opportunities(self, state: _State, clues: Clues) -> tuple[InvestigationOpportunity, ...]:
        found = {}
        for lead in state.identification.leads:
            operation = OPERATION_FOR[lead.reason]
            key = f"op:{operation.value}:{lead.evidence_ref}"
            if key in state.seen:
                continue
            if (
                operation == ToolName.LOOKUP_GAPS
                and state.bound_tools
                and not any(
                    c.query == "lacunas" and lead.evidence_ref in c.issue_ids
                    for c in state.bound_tools.result.coverage
                )
            ):
                continue
            if operation == ToolName.LOOKUP_OCCURRENCES and not state.candidate_refs:
                continue
            if operation == ToolName.SEARCH_PAYMENTS and not (
                clues.amounts or clues.dates or clues.protocols or state.supplier_refs
            ):
                continue
            if operation == ToolName.RESOLVE_SUPPLIER and not (clues.suppliers or clues.tax_ids):
                continue
            found.setdefault(operation, InvestigationOpportunity(lead=lead, operation=operation))
        return tuple(found.values())

    @staticmethod
    def _suggest_args(opportunity, state, clues):
        match opportunity.operation:
            case ToolName.RESOLVE_SUPPLIER:
                mentions = (*clues.suppliers, *clues.tax_ids)
                return {"mention": mentions[0]} if mentions else {}
            case ToolName.SEARCH_PAYMENTS:
                if clues.amounts:
                    amount = clues.amounts[0]
                    return {"min_cents": amount.low, "max_cents": amount.high}
                if clues.dates:
                    window = clues.dates[0]
                    return {
                        "from_date": window.start.isoformat(),
                        "to_date": window.end.isoformat(),
                    }
                if clues.protocols:
                    return {"protocol": min(clues.protocols)}
                if state.supplier_refs:
                    return {"supplier_ref": next(iter(state.supplier_refs))}
            case ToolName.LOOKUP_OCCURRENCES:
                return {"candidate_ref": next(iter(state.candidate_refs))}
            case ToolName.LOOKUP_GAPS:
                return {
                    "hypothesis_ref": next(
                        ref
                        for ref, issue in state.gap_refs.items()
                        if issue == opportunity.lead.evidence_ref
                    )
                }
        return {}

    def _ask_model(self, request, interpretation, clues, state, opportunities, report):
        for lead in (o.lead for o in opportunities):
            if lead.reason == InvestigationReason.RELEVANT_COVERAGE_GAP:
                handle = f"g{len(state.gap_refs) + 1}"
                state.gap_refs.setdefault(handle, lead.evidence_ref)
        payload = {
            "pedido": request.text,
            "oportunidades": [
                {
                    "motivo": o.lead.reason.value,
                    "tool": o.operation.value,
                    "args": self._suggest_args(o, state, clues),
                }
                for o in opportunities
            ],
            "indicios": [
                {"campo": m.field.value, "literal": m.literal, "estado": m.status.value}
                for m in interpretation.mentions
            ],
            "referencias": {
                "fornecedores": sorted(state.supplier_refs),
                "pagamentos": sorted(state.candidate_refs),
                "lacunas": sorted(state.gap_refs),
            },
            "resumos_autorizados": [s.model_dump(mode="json") for s in state.view],
            "inconclusivo": not state.view,
        }
        try:
            reply = self.backend.chat(
                SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False), Proposal.schema
            )
        except InferenceError:
            return None
        report.prompt_tokens += reply.prompt_tokens
        report.output_tokens += reply.output_tokens
        report.seconds += reply.seconds
        try:
            data = json.loads(reply.content)
            tool = data["tool"]
            args = data.get("args", {})
            if tool != STOP and (
                tool not in {t.value for t in ToolName} or not isinstance(args, dict)
            ):
                return None
        except ValueError, KeyError, TypeError:
            return None
        return tool, args

    def _execute(self, request, clues, state, opportunities, proposal, report) -> None:
        tool_name, raw_args = proposal
        name = ToolName(tool_name)
        permitted = {o.operation: o for o in opportunities}
        if name not in permitted:
            raise ValueError("operação sem motivo comprovado")
        args = ARGUMENT_MODELS[name].model_validate_json(json.dumps(raw_args))
        fingerprint = f"{name.value}:{args.model_dump_json()}"
        if fingerprint in state.seen:
            raise ValueError("chamada repetida")
        state.seen.add(fingerprint)
        candidate_id = self._check_scope(name, args, clues, state)
        lead = permitted[name].lead
        state.seen.add(f"op:{name.value}:{lead.evidence_ref}")
        tools = state.bound_tools or self.tools
        if state.bound_tools:
            args, ctx = self._bind_scope(state, args, candidate_id)
        else:
            ctx = ToolContext(
                request_id=request.request_id,
                requester=request.requester,
                snapshot=state.retrieval.snapshot,
                evidence_refs=(lead.evidence_ref,),
            )
        if tools is None:
            raise RuntimeError("ferramentas indisponíveis")
        try:
            result = getattr(tools, name.value)(args, ctx)
            report.tool_calls.append(name.value)
            merged = merge_retrieval(state.retrieval, result, candidate_id)
        except ValueError as error:
            if not state.bound_tools:
                raise
            raise RuntimeError("resultado de ferramenta real inconsistente") from error
        if result.suppliers:
            authorized_ids = self.authorizations(
                request, merged, [item.candidate_id for item in merged.candidates]
            )
            allowed_suppliers = {
                via.supplier_id.value
                for item in merged.candidates
                if authorized_ids[item.candidate_id].status == AuthorizationStatus.ALLOWED
                for via in item.occurrences
            }
            for hypothesis in result.suppliers:
                ref = hypothesis.evidence_ref
                if (
                    hypothesis.supplier_id in allowed_suppliers
                    and ref not in state.supplier_refs.values()
                ):
                    state.supplier_refs[f"h{len(state.supplier_refs) + 1}"] = ref
        identification = self.verifier.verify(request, state.interpretation, merged)
        state.retrieval, state.identification = merged, identification
        self._expose(request, state, result.candidates)

    @staticmethod
    def _bind_scope(state, args, candidate_id):
        tools = state.bound_tools
        ref = None
        if isinstance(args, OccurrenceArgs):
            candidate = next(
                c for c in state.retrieval.candidates if c.candidate_id == candidate_id
            )
            ref = tools.candidate_reference(candidate)
            args = OccurrenceArgs(candidate_ref=ref)
        elif isinstance(args, GapArgs):
            issue = state.gap_refs[args.hypothesis_ref]
            coverage = next(
                (c for c in tools.result.coverage if c.query == "lacunas" and issue in c.issue_ids),
                None,
            )
            if coverage is None:
                raise ValueError("lacuna fora da cobertura original")
            ref = tools.gap_reference(coverage, issue)
            args = GapArgs(hypothesis_ref=ref)
        elif isinstance(args, PaymentSearchArgs) and args.supplier_ref:
            ref = state.supplier_refs[args.supplier_ref]
            args = args.model_copy(update={"supplier_ref": ref})
        return args, tools.context((ref,) if ref else ())

    def _check_scope(self, name, args, clues: Clues, state: _State) -> str | None:
        if isinstance(args, SupplierArgs):
            allowed = {normalize_token(s) for s in (*clues.suppliers, *clues.tax_ids)}
            if normalize_token(args.mention) not in allowed:
                raise ValueError("menção fora do pedido")
        elif isinstance(args, PaymentSearchArgs):
            if args.protocol and protocol_key(args.protocol) not in clues.protocols:
                raise ValueError("protocolo fora do pedido")
            if args.supplier_ref and args.supplier_ref not in state.supplier_refs:
                raise ValueError("referência de fornecedor desconhecida")
            if (
                args.from_date
                and args.to_date
                and not any(
                    w.start <= args.from_date and args.to_date <= w.end for w in clues.dates
                )
            ):
                raise ValueError("datas fora do indício do pedido")
            if (
                args.min_cents is not None
                and args.max_cents is not None
                and not any(
                    r.low <= args.min_cents and args.max_cents <= r.high for r in clues.amounts
                )
            ):
                raise ValueError("valores fora do indício do pedido")
        elif isinstance(args, OccurrenceArgs):
            if args.candidate_ref not in state.candidate_refs:
                raise ValueError("candidato não exposto")
            return state.candidate_refs[args.candidate_ref]
        elif isinstance(args, GapArgs) and args.hypothesis_ref not in state.gap_refs:
            raise ValueError("lacuna desconhecida")
        return None

    def _expose(self, request, state: _State, incoming_candidates) -> None:
        """Gate 1: só resumos de candidatos com autorização demonstrada chegam ao modelo."""
        open_issues = set(state.identification.gap_ids) | set(state.identification.conflict_ids)
        uncertain = any(
            query.required and query.status in (CoverageStatus.FAILED, CoverageStatus.PENDING)
            for query in state.retrieval.coverage
        ) or any(
            issue.issue_id in open_issues
            and (issue.scope is None or issue.kind == IssueKind.SOURCE_UNAVAILABLE)
            for issue in state.retrieval.issues
        )
        if uncertain:
            state.candidate_refs.clear()
            state.supplier_refs.clear()
            state.view = ()
            return
        ctx = ToolContext(
            request_id=request.request_id,
            requester=request.requester,
            snapshot=state.retrieval.snapshot,
            evidence_refs=(),
        )
        by_id = {c.candidate_id: c for c in state.retrieval.candidates}
        state.candidate_refs = {
            ref: identifier
            for ref, identifier in state.candidate_refs.items()
            if identifier in by_id
            and self.authorizer.authorize(
                request,
                by_id[identifier],
                state.retrieval,
            ).status
            == AuthorizationStatus.ALLOWED
        }
        entries = []
        considered = dict.fromkeys(
            [candidate.candidate_id for candidate in incoming_candidates]
            + list(state.candidate_refs.values())
        )
        for identifier in considered:
            candidate = by_id.get(identifier)
            if candidate is None:
                continue
            auth = self.authorizer.authorize(request, candidate, state.retrieval)
            if auth.status != AuthorizationStatus.ALLOWED:
                continue
            try:
                selected = select_via(candidate, state.retrieval)
                via = selected.occurrence
            except VerificationError, _Defect:
                continue
            ref = next(
                (
                    ref
                    for ref, identifier in state.candidate_refs.items()
                    if identifier == candidate.candidate_id
                ),
                None,
            )
            if ref is None:
                ref = f"c{state.next_candidate_ref}"
                state.next_candidate_ref += 1
            entries.append(
                AuthorizedSummary(
                    candidate_id=candidate.candidate_id,
                    summary=LLMSummary(
                        candidate_ref=ref,
                        payment_date=None if selected.disagreement else via.payment_date.value,
                        amount_cents=None if selected.disagreement else via.amount_cents.value,
                    ),
                    authorization=auth,
                )
            )
        view = project_tool_view(ctx, tuple(entries), limit=self.limits.summaries_per_return)
        ids = {e.summary.candidate_ref: e.candidate_id for e in entries}
        for summary in view.summaries:
            state.candidate_refs[summary.candidate_ref] = ids[summary.candidate_ref]
        allowed_suppliers = {
            via.supplier_id.value
            for identifier in state.candidate_refs.values()
            for via in by_id[identifier].occurrences
            if via.supplier_id.value is not None
        }
        if state.bound_tools:
            state.supplier_refs = {
                handle: ref
                for handle, ref in state.supplier_refs.items()
                if state.bound_tools.supplier_in_scope(ref, allowed_suppliers)
            }
        state.view = view.summaries
