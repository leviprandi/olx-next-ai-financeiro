"""Investigation Path: roteador objetivo, ferramentas restritas e portão de exposição.

O LLM só *propõe* uma chamada de um catálogo fechado; o backend decide se é permitida,
valida cada argumento contra os indícios do pedido, injeta identidade e escopo, executa a
consulta somente leitura, mantém o resultado completo internamente e devolve ao modelo
apenas resumos autorizados e minimizados (Gate 1, D21). O resultado final nunca depende de
texto produzido pelo modelo.
"""

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import AuthorizationStatus
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import (
    IssueKind,
    PaymentCandidate,
    RetrievalResult,
)
from olx_finance.contracts.tools import (
    ARGUMENT_MODELS,
    AuthorizedSummary,
    DocumentSearchArgs,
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
from .native import Conclusion, function_tool, load_skill, tool_calls, tool_message
from .openrouter import OpenRouterBackend
from .temporal import normalize_token

OPERATION_FOR = {
    InvestigationReason.SUPPLIER_HYPOTHESES: ToolName.RESOLVE_SUPPLIER,
    InvestigationReason.STRUCTURED_MATCH_CONFLICT: ToolName.SEARCH_PAYMENTS,
    InvestigationReason.OCCURRENCE_DISAGREEMENT: ToolName.LOOKUP_OCCURRENCES,
    InvestigationReason.RELEVANT_COVERAGE_GAP: ToolName.LOOKUP_GAPS,
}
STOP = "encerrar"
DOCUMENT_TOOL = "buscar_evidencias"
PROMPT_VERSION = "contextual-inv-1"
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
        "additionalProperties": False,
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
    failure: str | None = None
    material_unverified: bool = False
    turn_details: list[dict] = field(default_factory=list)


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

    def has_useful_operation(self, request, interpretation, retrieval, identification):
        if not self.tools_factory or not isinstance(self.backend, OpenRouterBackend):
            return bool(identification.leads)
        state = _State(interpretation, retrieval, identification)
        state.bound_tools = self.tools_factory(request, interpretation, retrieval)
        self._expose(request, state)
        clues = extract_clues(interpretation, request.requester.reference_at)
        return bool(self._native_tools(state, clues))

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
        self._expose(request, state)
        if isinstance(self.backend, OpenRouterBackend):
            return self._run_native(request, clues, state, report)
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
    def _run_native(self, request, clues, state, report):
        if state.bound_tools is None or not state.bound_tools.retrieval.document_search:
            raise InferenceError("perfil nativo sem busca documental obrigatória")
        if not any(
            item.required and item.query == "documental" for item in state.retrieval.coverage
        ):
            raise InferenceError("cobertura documental obrigatória ausente")
        skill, _ = load_skill()
        current = self._native_context(request, clues, state, report)
        history = [
            {"role": "system", "content": skill},
            {"role": "user", "content": json.dumps(current, ensure_ascii=False)},
        ]
        visible, issued = set(current["refs"]), set()
        idle = 0
        reminder = False
        declared = {}
        metric_start = len(self.backend.metrics)
        try:
            for turn in range(self.limits.investigation_turns - 1):
                if (
                    report.attempts >= self.limits.tool_attempts
                    or idle >= self.limits.max_idle_turns
                ):
                    break
                tools = self._native_tools(state, clues)
                if not tools:
                    break
                allowed = {tool["function"]["name"]: tool for tool in tools}
                declared.update(allowed)
                detail = {
                    "turno": turn + 1,
                    "modo": "selecao",
                    "propostas": 0,
                    "aceitas": 0,
                    "rejeitadas": 0,
                    "executadas": 0,
                    "progresso": False,
                }
                report.turn_details.append(detail)
                report.turns += 1
                message = self.backend.tool_turn(history, tools=tools, structured=False)
                calls = tool_calls(message)
                detail["propostas"] = len(calls)
                if not calls:
                    history.append(message)
                    if report.attempts:
                        break
                    if reminder:
                        raise InferenceError("oportunidade útil sem consulta")
                    reminder = True
                    history.append(
                        {
                            "role": "user",
                            "content": "Há consulta elegível para testar a lacuna. Escolha uma ferramenta "
                            "útil entre as opções do backend. Conclua só se o retorno já fundamentar a hipótese.",
                        }
                    )
                    continue
                if (
                    len(calls) > self.limits.tools_per_turn
                    or len(calls) + report.attempts > self.limits.tool_attempts
                    or any(call.identifier in issued for call in calls)
                ):
                    detail["rejeitadas"] = len(calls)
                    raise InferenceError("limite ou IDs de tool calling inválidos")
                history.append(message)
                before = self._signature(state.identification)
                prior_issues = {item.issue_id for item in state.retrieval.issues}
                prior_candidates = {item.candidate_id for item in state.retrieval.candidates}
                called, rejected = len(report.tool_calls), report.rejected
                for call in calls:
                    issued.add(call.identifier)
                    report.attempts += 1
                    if call.name in allowed:
                        response = self._native_execute(request, clues, state, call, report)
                    else:
                        report.rejected += 1
                        response = {"erro": "operacao_ou_argumento_fora_do_escopo"}
                    visible.update(response.get("refs", []))
                    history.append(tool_message(call, response))
                detail["aceitas"] = len(calls) - (report.rejected - rejected)
                detail["executadas"] = len(report.tool_calls) - called
                detail["rejeitadas"] = report.rejected - rejected
                detail["novas_lacunas"] = len(set(state.identification.gap_ids) - prior_issues)
                detail["novos_candidatos"] = len(
                    {item.candidate_id for item in state.retrieval.candidates} - prior_candidates
                )
                detail["progresso"] = before != self._signature(state.identification)
                if detail["progresso"]:
                    idle = 0
                    report.progress_turns += 1
                else:
                    idle += 1
            if not report.tool_calls and self._native_tools(state, clues):
                raise InferenceError("oportunidade útil sem consulta executada")

            detail = {
                "turno": report.turns + 1,
                "modo": "conclusao",
                "propostas": 0,
                "aceitas": 0,
                "rejeitadas": 0,
                "executadas": 0,
                "progresso": False,
            }
            report.turn_details.append(detail)
            report.turns += 1
            history.append(
                {
                    "role": "user",
                    "content": "Conclua agora com um único objeto JSON conforme o contrato da Skill.",
                }
            )
            message = self.backend.tool_turn(
                history, tools=tuple(declared.values()), allow_tools=False, structured=True
            )
            if calls := tool_calls(message):
                detail.update(propostas=len(calls), rejeitadas=len(calls))
                raise InferenceError("ferramenta na fase de conclusão")
            conclusion = Conclusion.model_validate_json(message.get("content") or "")
            conclusion.verify(visible, candidate_refs=state.candidate_refs)
            if conclusion.estado == "identificado" and (
                state.identification.status != IdentificationStatus.IDENTIFIED
                or (
                    conclusion.candidato is not None
                    and state.candidate_refs[conclusion.candidato]
                    != state.identification.selected_candidate_id
                )
            ):
                raise InferenceError("hipótese sem sustentação determinística")
            report.stop_reason = "conclusao_validada"
        except (InferenceError, VerificationError, ValueError, RuntimeError, sqlite3.Error) as exc:
            report.failure = type(exc).__name__
            report.stop_reason = str(exc) if isinstance(exc, InferenceError) else report.failure
        finally:
            for metric in self.backend.metrics[metric_start:]:
                report.prompt_tokens += metric.get("entrada") or 0
                report.output_tokens += metric.get("saida") or 0
                report.seconds += metric["segundos"]
        return state.retrieval, state.identification, report

    @staticmethod
    def _document_fields(state, clues):
        if (
            not state.bound_tools
            or not state.bound_tools.retrieval.document_search
            or not any(
                issue.kind == IssueKind.UNPARSED_FRAGMENT
                and issue.scope == "documental"
                and issue.issue_id in state.identification.gap_ids
                for issue in state.retrieval.issues
            )
        ):
            return ()
        vias = [
            via
            for candidate in state.retrieval.candidates
            if candidate.protocol
            for via in candidate.occurrences
        ]
        has_tax = bool(clues.tax_ids or any(via.supplier_id.value for via in vias))
        return tuple(
            field
            for field, available in (
                ("fornecedor", bool(clues.suppliers) or has_tax),
                ("cnpj", has_tax),
                (
                    "valor",
                    bool(clues.amounts or any(via.amount_cents.value is not None for via in vias)),
                ),
                ("data", bool(clues.dates or any(via.payment_date.value for via in vias))),
            )
            if available
        )

    def _native_tools(self, state, clues):
        descriptions = {
            ToolName.RESOLVE_SUPPLIER: "Confronta menção literal de fornecedor com cadastro e aliases.",
            ToolName.SEARCH_PAYMENTS: "Busca candidatos estruturados pelos indícios e referências do pedido.",
            ToolName.LOOKUP_OCCURRENCES: "Compara ocorrências vinculadas a uma referência de pagamento.",
            ToolName.LOOKUP_GAPS: "Verifica uma lacuna localizada, inclusive equivalência integral de via XML.",
        }
        tools = [
            function_tool(
                op.operation.value,
                descriptions[op.operation],
                ARGUMENT_MODELS[op.operation].model_json_schema(),
            )
            for op in self._opportunities(state, clues)
        ]
        if fields := self._document_fields(state, clues):
            schema = DocumentSearchArgs.model_json_schema()
            schema["properties"]["campos"]["items"]["enum"] = list(fields)
            tools.append(
                function_tool(
                    DOCUMENT_TOOL,
                    "Expande por OR, sem protocolo, só com atributos do pedido e seus candidatos. "
                    "Retorna sinais de lacuna e referências autorizadas; o backend testa o vínculo.",
                    schema,
                )
            )
        return tuple(tools)

    def _native_context(self, request, clues, state, report):
        payload = self._model_payload(
            request, state.interpretation, clues, state, self._opportunities(state, clues)
        )
        payload.pop("pedido")  # Só literais da interpretação validados pelo backend.
        payload["refs"] = sorted(set().union(*payload["referencias"].values()))
        payload["sinais"] = {
            "expansao_documental": self._document_fields(state, clues),
            "estado": state.identification.status.value,
            "lacunas": bool(state.identification.gap_ids),
            "conflito": bool(state.identification.conflict_ids),
        }
        payload["tentativas_restantes"] = self.limits.tool_attempts - report.attempts
        return payload

    def _native_execute(self, request, clues, state, call, report):
        prior_issues = {item.issue_id for item in state.retrieval.issues}
        before = self._signature(state.identification)
        try:
            if call.name == DOCUMENT_TOOL:
                args = DocumentSearchArgs.model_validate_json(call.arguments)
                if not set(args.campos) <= set(self._document_fields(state, clues)):
                    raise ValueError("campo documental sem indício")
                fingerprint = f"{DOCUMENT_TOOL}:{','.join(sorted(set(args.campos)))}"
                if fingerprint in state.seen:
                    raise ValueError("consulta repetida")
                state.seen.add(fingerprint)
                tools = state.bound_tools
                result = tools.buscar_evidencias(args, tools.context())
                report.material_unverified = True
                before = {issue.issue_id for issue in state.retrieval.issues}
                state.retrieval = merge_retrieval(state.retrieval, result, None)
                state.identification = self.verifier.verify(
                    request, state.interpretation, state.retrieval
                )
                for issue in result.issues:
                    if issue.issue_id not in before:
                        state.gap_refs[f"g{len(state.gap_refs) + 1}"] = issue.issue_id
                self._expose(request, state)
                report.tool_calls.append(DOCUMENT_TOOL)
                report.material_unverified = False
            else:
                args = json.loads(call.arguments)
                if not isinstance(args, dict):
                    raise ValueError("argumentos devem ser um objeto")
                self._execute(
                    request,
                    clues,
                    state,
                    self._opportunities(state, clues),
                    (call.name, args),
                    report,
                )
        except ValueError, VerificationError, _Defect:
            report.rejected += 1
            return {"erro": "operacao_ou_argumento_fora_do_escopo"}
        context = self._native_context(request, clues, state, report)
        context["verificacao"] = {
            "mudou_estado_verificado": before != self._signature(state.identification),
            "novas_lacunas": len(set(state.identification.gap_ids) - prior_issues),
        }
        return context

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
            if (
                operation == ToolName.LOOKUP_OCCURRENCES
                and lead.evidence_ref not in state.candidate_refs.values()
            ):
                continue
            if operation == ToolName.SEARCH_PAYMENTS and not state.supplier_refs:
                # A busca obrigatória já cruzou os indícios fornecidos. Uma
                # referência nova permite confrontar a hipótese de fornecedor.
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
                args = {"supplier_ref": next(iter(state.supplier_refs))}
                if len(clues.amounts) == 1:
                    amount = clues.amounts[0]
                    args.update(min_cents=amount.low, max_cents=amount.high)
                if len(clues.dates) == 1:
                    window = clues.dates[0]
                    args.update(from_date=window.start.isoformat(), to_date=window.end.isoformat())
                if len(clues.protocols) == 1:
                    args["protocol"] = next(iter(clues.protocols))
                return args
            case ToolName.LOOKUP_OCCURRENCES:
                return {
                    "candidate_ref": next(
                        ref
                        for ref, identifier in state.candidate_refs.items()
                        if identifier == opportunity.lead.evidence_ref
                    )
                }
            case ToolName.LOOKUP_GAPS:
                return {
                    "hypothesis_ref": next(
                        ref
                        for ref, issue in state.gap_refs.items()
                        if issue == opportunity.lead.evidence_ref
                    )
                }
        return {}

    def _model_payload(self, request, interpretation, clues, state, opportunities):
        for lead in (o.lead for o in opportunities):
            if lead.reason == InvestigationReason.RELEVANT_COVERAGE_GAP:
                if lead.evidence_ref not in state.gap_refs.values():
                    state.gap_refs[f"g{len(state.gap_refs) + 1}"] = lead.evidence_ref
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
        return payload

    def _ask_model(self, request, interpretation, clues, state, opportunities, report):
        payload = self._model_payload(request, interpretation, clues, state, opportunities)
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
            if not isinstance(data, dict) or set(data) - {"tool", "args"}:
                return None
            tool = data["tool"]
            args = data.get("args", {})
            if not isinstance(args, dict) or tool not in (STOP, *(item.value for item in ToolName)):
                return None
            if tool == STOP and args:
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
            report.material_unverified = True
            merged = merge_retrieval(state.retrieval, result, candidate_id)
        except ValueError as error:
            if not state.bound_tools:
                raise
            raise RuntimeError("resultado de ferramenta real inconsistente") from error
        identification = self.verifier.verify(request, state.interpretation, merged)
        if result.suppliers and identification.proven_boundary:
            authorized_ids = self.authorizations(
                request, merged, identification.plausible_candidate_ids
            )
            allowed_suppliers = {
                via.supplier_id.value
                for item in merged.candidates
                if item.candidate_id in authorized_ids
                and authorized_ids[item.candidate_id].status == AuthorizationStatus.ALLOWED
                for via in item.occurrences
            }
            for hypothesis in result.suppliers:
                ref = hypothesis.evidence_ref
                if (
                    hypothesis.supplier_id in allowed_suppliers
                    and ref not in state.supplier_refs.values()
                ):
                    state.supplier_refs[f"h{len(state.supplier_refs) + 1}"] = ref
        state.retrieval, state.identification = merged, identification
        self._expose(request, state)
        report.material_unverified = False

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

    def _expose(self, request, state: _State) -> None:
        """Gate 1: referências opacas; fatos só após identificar e autorizar."""
        identification = state.identification
        state.view = ()
        old_refs = {identifier: ref for ref, identifier in state.candidate_refs.items()}
        state.candidate_refs.clear()
        if not identification.proven_boundary:
            state.supplier_refs.clear()
        auths = self.authorizations(
            request, state.retrieval, identification.plausible_candidate_ids
        )
        for identifier in identification.plausible_candidate_ids:
            if auths[identifier].status != AuthorizationStatus.ALLOWED:
                continue
            ref = old_refs.get(identifier)
            if ref is None:
                ref = f"c{state.next_candidate_ref}"
                state.next_candidate_ref += 1
            state.candidate_refs[ref] = identifier
            if len(state.candidate_refs) >= self.limits.summaries_per_return:
                break
        if state.bound_tools and state.supplier_refs:
            allowed_suppliers = {
                via.supplier_id.value
                for candidate in state.retrieval.candidates
                if candidate.candidate_id in state.candidate_refs.values()
                for via in candidate.occurrences
                if via.supplier_id.value is not None
            }
            state.supplier_refs = {
                handle: ref
                for handle, ref in state.supplier_refs.items()
                if state.bound_tools.supplier_in_scope(ref, allowed_suppliers)
            }
        if identification.status != IdentificationStatus.IDENTIFIED:
            return
        identifier = identification.selected_candidate_id
        ref = next(
            (ref for ref, value in state.candidate_refs.items() if value == identifier), None
        )
        if ref is None:
            return
        candidate = next(c for c in state.retrieval.candidates if c.candidate_id == identifier)
        selected = select_via(candidate, state.retrieval)
        if selected.disagreement:
            return
        via = selected.occurrence
        context = ToolContext(
            request_id=request.request_id,
            requester=request.requester,
            snapshot=state.retrieval.snapshot,
            evidence_refs=(),
        )
        entry = AuthorizedSummary(
            candidate_id=identifier,
            summary=LLMSummary(
                candidate_ref=ref,
                payment_date=via.payment_date.value,
                amount_cents=via.amount_cents.value,
            ),
            authorization=auths[identifier],
        )
        state.view = project_tool_view(context, (entry,), limit=1).summaries
