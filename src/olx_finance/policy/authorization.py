"""Autorização por candidato (AUT-01–06). Depende só de cadastro e fatos verificados.

Resultado ``indeterminada`` nunca autoriza nem é tratado como negativa. A política não
conhece o modelo de linguagem: nada do texto do pedido entra aqui.
"""

from olx_finance.contracts.policy import AuthorizationResult, AuthorizationStatus
from olx_finance.contracts.request import IdentityStatus, Request
from olx_finance.contracts.retrieval import (
    IssueKind,
    PaymentCandidate,
    Quality,
    RetrievalResult,
)
from olx_finance.contracts.verification import CenterOrigin
from olx_finance.data.catalog import department as department_key
from olx_finance.data.linkage import material_link

from .directory import OrgDirectory, PolicyConfig, normalize_center
from .verifier import (
    DeterministicVerifier,
    VerificationError,
    _Defect,
    select_via,
    verified_duplicate_sources,
)


class CandidateAuthorizer:
    def __init__(
        self,
        directory: OrgDirectory,
        verifier: DeterministicVerifier | None = None,
        config: PolicyConfig | None = None,
    ) -> None:
        self.directory = directory
        self.verifier = verifier or DeterministicVerifier(directory)
        self.config = config or PolicyConfig()

    def authorize(
        self, request: Request, candidate: PaymentCandidate, retrieval: RetrievalResult
    ) -> AuthorizationResult:
        def outcome(status: AuthorizationStatus, reason: str, rule: str | None = None):
            return AuthorizationResult(
                request_id=request.request_id,
                snapshot=retrieval.snapshot,
                candidate_id=candidate.candidate_id,
                status=status,
                reason=reason,
                rule=rule,
            )

        requester = request.requester
        if requester.identity_status != IdentityStatus.RESOLVED or not requester.department_id:
            return outcome(AuthorizationStatus.INDETERMINATE, "identidade_nao_resolvida")
        try:
            via = select_via(candidate, retrieval)
            center = self.verifier.effective_center(candidate, via.occurrence, retrieval)
        except VerificationError, _Defect:
            return outcome(AuthorizationStatus.INDETERMINATE, "via_ou_centro_indeterminado")
        if center.origin == CenterOrigin.UNDETERMINED or center.center_id is None:
            return outcome(AuthorizationStatus.INDETERMINATE, "centro_indeterminado")
        if _open_center(candidate, center.center_id, retrieval):
            return outcome(AuthorizationStatus.INDETERMINATE, "vinculo_com_centro_indeterminado")
        department = requester.department_id
        if normalize_center(center.center_id) == normalize_center(self.config.payroll_center):
            allowed = department_key(department) in {
                department_key(area) for area in self.config.payroll_departments
            }
            return outcome(
                AuthorizationStatus.ALLOWED if allowed else AuthorizationStatus.DENIED,
                "folha_rh_ou_financas" if allowed else "folha_outra_area",
                "RN01",
            )
        owner = self.directory.center_owner(center.center_id)
        if owner is None:
            return outcome(AuthorizationStatus.INDETERMINATE, "centro_sem_area_cadastrada")
        if owner == department:
            return outcome(AuthorizationStatus.ALLOWED, "area_dona_do_centro", "RN02")
        return outcome(AuthorizationStatus.DENIED, "area_diferente_do_centro", "RN02")


def _open_center(candidate, center, retrieval):
    """Um vínculo material com centro desconhecido ou divergente limita também o Gate 1."""
    duplicates = verified_duplicate_sources(retrieval, candidate.protocol)
    if any(
        issue.source not in duplicates
        and (
            issue.scope == f"vinculo:{candidate.protocol}"
            or (
                issue.scope == f"protocolo:{candidate.protocol}"
                and issue.source is not None
                and issue.kind in (IssueKind.INVALID_FIELD, IssueKind.UNPARSED_FRAGMENT)
                and "protocol" in issue.affected_fields
            )
        )
        for issue in retrieval.issues
    ):
        return True
    if any(
        item.cost_center.quality
        in (Quality.PARSE_FAILED, Quality.UNKNOWN_TRUNCATED, Quality.INVALID)
        for item in candidate.occurrences
    ):
        return True
    return any(
        auxiliary.cost_center.value != center
        and any(material_link(auxiliary, via) for via in candidate.occurrences)
        for other in retrieval.candidates
        if other.protocol is None
        for auxiliary in other.occurrences
    )
