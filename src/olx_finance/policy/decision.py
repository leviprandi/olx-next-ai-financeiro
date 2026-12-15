"""Motor determinístico de decisão (OPR-02/03/05, D23, R2). Fail-closed, sem LLM."""

import re
from collections.abc import Mapping

from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import (
    Action,
    AuthorizationResult,
    AuthorizationStatus,
    DecisionReason,
    DecisionResult,
    EvaluationReferences,
)
from olx_finance.contracts.request import IdentityStatus, Request
from olx_finance.contracts.retrieval import (
    CoverageStatus,
    PaymentCandidate,
    RetrievalResult,
)
from olx_finance.contracts.verification import (
    CenterOrigin,
    IdentificationResult,
    IdentificationStatus,
    InvestigationReason,
)

from .clues import extract_clues, protocol_key
from .mode import OperationalMode, resolve_mode

MAX_LISTED = 6


def natural_key(value: str) -> list[tuple[int, int | str]]:
    """Ordem crescente que respeita números dentro do protocolo (SYN-9 < SYN-10)."""
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", value)
        if part
    ]


def _escalate(
    request_id: str,
    reason: DecisionReason,
    rule: str | None = None,
    protocols: tuple[str, ...] = (),
    file: str | None = None,
) -> DecisionResult:
    return DecisionResult(
        request_id=request_id,
        action=Action.ESCALATE,
        reason=reason,
        rule=rule,
        references=EvaluationReferences(protocols=protocols, file=file),
    )


def _clarify(
    request_id: str, reason: DecisionReason, protocols: tuple[str, ...] = ()
) -> DecisionResult:
    return DecisionResult(
        request_id=request_id,
        action=Action.CLARIFY,
        reason=reason,
        references=EvaluationReferences(protocols=protocols),
    )


def technical_failure(request_id: str) -> DecisionResult:
    return _escalate(request_id, DecisionReason.TECHNICAL_FAILURE)


def safe_escalation(request_id: str, reason: DecisionReason) -> DecisionResult:
    """Escalonamento sem referências, para falhas, identidade inválida e impedimentos."""
    return _escalate(request_id, reason)


def decide(
    request: Request,
    interpretation: InterpretedRequest,
    identification: IdentificationResult,
    retrieval: RetrievalResult,
    authorizations: Mapping[str, AuthorizationResult],
    *,
    mode: OperationalMode | str | None = None,
) -> DecisionResult:
    mode = resolve_mode(mode)
    identification.verify_against(retrieval)
    rid = request.request_id
    if request.requester.identity_status != IdentityStatus.RESOLVED:
        return _escalate(rid, DecisionReason.INVALID_IDENTITY)
    for candidate_id, auth in authorizations.items():
        if (auth.request_id, auth.snapshot, auth.candidate_id) != (
            rid,
            retrieval.snapshot,
            candidate_id,
        ):
            raise ValueError("autorização de outro pedido ou snapshot")
    candidates = {c.candidate_id: c for c in retrieval.candidates}
    match identification.status:
        case IdentificationStatus.IDENTIFIED:
            return _identified(rid, identification, candidates, authorizations, mode)
        case IdentificationStatus.AMBIGUOUS:
            return _ambiguous(rid, identification, candidates, authorizations)
        case IdentificationStatus.INSUFFICIENT_INFORMATION:
            return _clarify(rid, DecisionReason.CLARIFICATION)
        case IdentificationStatus.CONCLUSIVE_ABSENCE:
            return _escalate(rid, DecisionReason.NO_MATCH)
        case _:
            return _defective(request, interpretation, identification, candidates, retrieval)


def _verified_protocol(candidate: PaymentCandidate) -> str | None:
    return candidate.protocol if candidate.protocol else None


def _identified(rid, identification, candidates, authorizations, mode) -> DecisionResult:
    candidate = candidates[identification.selected_candidate_id]
    via = next(
        o for o in candidate.occurrences if o.occurrence_id == identification.selected_occurrence_id
    )
    auth = authorizations.get(candidate.candidate_id)
    protocol = _verified_protocol(candidate)
    file = via.source.file_id
    center_known = identification.effective_center.origin != CenterOrigin.UNDETERMINED
    if auth is None or auth.status == AuthorizationStatus.INDETERMINATE or not center_known:
        refs = ((protocol,) if protocol else (), file if protocol else None)
        return _escalate(rid, DecisionReason.ACCESS_UNDETERMINED, None, refs[0], refs[1])
    if auth.status == AuthorizationStatus.DENIED:
        refs = ((protocol,) if protocol else (), file if protocol else None)
        return _escalate(rid, DecisionReason.ACCESS_DENIED, auth.rule, refs[0], refs[1])
    if protocol is None:
        return _escalate(rid, DecisionReason.QUALITY)
    if any(
        lead.reason == InvestigationReason.OCCURRENCE_DISAGREEMENT for lead in identification.leads
    ):
        return _escalate(rid, DecisionReason.CONFLICT)
    if resolve_mode(mode) == OperationalMode.CONTINGENCY:
        return _escalate(rid, DecisionReason.OPERATIONAL_RESTRICTION)
    return DecisionResult(
        request_id=rid,
        action=Action.SEND,
        reason=DecisionReason.AUTHORIZED,
        rule=auth.rule,
        references=EvaluationReferences(protocols=(protocol,), file=file),
    )


def _ambiguous(rid, identification, candidates, authorizations) -> DecisionResult:
    ids = identification.plausible_candidate_ids
    all_denied = all(
        (a := authorizations.get(i)) is not None and a.status == AuthorizationStatus.DENIED
        for i in ids
    )
    if identification.proven_boundary and all_denied:
        rules = {authorizations[i].rule for i in ids}
        return _escalate(
            rid, DecisionReason.ACCESS_DENIED, rules.pop() if len(rules) == 1 else None
        )
    protocols: tuple[str, ...] = ()
    if identification.proven_boundary:
        listed = [_verified_protocol(candidates[i]) for i in ids]
        if all(listed):
            protocols = tuple(sorted(set(listed), key=natural_key))
    return _clarify(rid, DecisionReason.AMBIGUITY, protocols)


def _defective(request, interpretation, identification, candidates, retrieval) -> DecisionResult:
    if any(item.required and item.status == CoverageStatus.FAILED for item in retrieval.coverage):
        return technical_failure(request.request_id)
    reason = DecisionReason.CONFLICT if identification.conflict_ids else DecisionReason.QUALITY
    clues = extract_clues(interpretation, request.requester.reference_at)
    plausible = [candidates[i] for i in identification.plausible_candidate_ids]
    if (
        len(plausible) == 1
        and plausible[0].protocol
        and clues.protocols
        and protocol_key(plausible[0].protocol) in clues.protocols
    ):
        return _escalate(request.request_id, reason, None, (plausible[0].protocol,))
    return _escalate(request.request_id, reason)
