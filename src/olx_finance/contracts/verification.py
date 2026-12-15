from enum import StrEnum
from typing import Literal, Protocol, Self

from pydantic import model_validator

from .interpretation import Contract, InterpretedRequest, Text
from .request import Request
from .retrieval import IssueKind, RetrievalResult


class IdentificationStatus(StrEnum):
    IDENTIFIED = "identificado"
    AMBIGUOUS = "ambiguo"
    INSUFFICIENT_INFORMATION = "informacao_insuficiente"
    CONCLUSIVE_ABSENCE = "ausencia_conclusiva"
    INCONCLUSIVE_DEFECT = "busca_inconclusiva_por_defeito"


class CenterOrigin(StrEnum):
    EXPLICIT = "explicito"
    DEFAULT = "fallback"
    UNDETERMINED = "indeterminado"


class EffectiveCenter(Contract):
    center_id: Text | None
    origin: CenterOrigin
    evidence_refs: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def determinate_center(self) -> Self:
        if self.origin == CenterOrigin.UNDETERMINED:
            if self.center_id is not None:
                raise ValueError("centro indeterminado não pode receber ID")
        elif self.center_id is None or not self.evidence_refs:
            raise ValueError("centro demonstrado exige identificador e evidência")
        return self


class InvestigationReason(StrEnum):
    SUPPLIER_HYPOTHESES = "hipoteses_de_fornecedor_distinguiveis"
    STRUCTURED_MATCH_CONFLICT = "indicios_estruturados_concorrentes"
    OCCURRENCE_DISAGREEMENT = "divergencia_entre_ocorrencias"
    RELEVANT_COVERAGE_GAP = "lacuna_relevante_com_escopo_pesquisavel"


class InvestigationLead(Contract):
    reason: InvestigationReason
    evidence_ref: Text


class IdentificationResult(Contract):
    request_id: Text
    snapshot: Text
    status: IdentificationStatus
    plausible_candidate_ids: tuple[Text, ...]
    proven_boundary: bool
    selected_candidate_id: Text | None = None
    selected_occurrence_id: Text | None = None
    effective_center: EffectiveCenter
    gap_ids: tuple[Text, ...] = ()
    residual_ids: tuple[Text, ...] = ()
    initial_class: Literal["A", "B", "C"] = "C"
    conflict_ids: tuple[Text, ...] = ()
    leads: tuple[InvestigationLead, ...] = ()

    @model_validator(mode="after")
    def coherent_identification(self) -> Self:
        candidates = self.plausible_candidate_ids
        if len(set(candidates)) != len(candidates):
            raise ValueError("candidatos plausíveis repetidos")
        if self.status == IdentificationStatus.IDENTIFIED:
            if not self.proven_boundary or candidates != (self.selected_candidate_id,):
                raise ValueError("identificação exige candidato único e delimitação demonstrada")
        elif (
            self.selected_candidate_id is not None
            or self.selected_occurrence_id is not None
            or self.effective_center.center_id is not None
        ):
            raise ValueError("seleção ou centro efetivo exige identificação")
        if self.residual_ids and self.status != IdentificationStatus.IDENTIFIED:
            raise ValueError("risco residual elegível exige identificação positiva")
        if self.status == IdentificationStatus.CONCLUSIVE_ABSENCE:
            if candidates or not self.proven_boundary or self.gap_ids or self.conflict_ids:
                raise ValueError("ausência conclusiva exige escopo pesquisado e sem impedimento")
        if self.status == IdentificationStatus.AMBIGUOUS and len(candidates) < 2:
            raise ValueError("ambiguidade de identificação exige hipóteses concorrentes")
        if self.status == IdentificationStatus.INCONCLUSIVE_DEFECT and not (
            self.gap_ids or self.conflict_ids
        ):
            raise ValueError("busca inconclusiva exige defeito relevante")
        return self

    def verify_against(self, retrieval: RetrievalResult) -> None:
        if (self.request_id, self.snapshot) != (retrieval.request_id, retrieval.snapshot):
            raise ValueError("verificação pertence a outro pedido ou snapshot")
        candidates = {item.candidate_id: item for item in retrieval.candidates}
        issues = {item.issue_id for item in retrieval.issues}
        if not set(self.plausible_candidate_ids) <= candidates.keys():
            raise ValueError("candidato sem evidência disponível")
        if not set(self.gap_ids + self.conflict_ids + self.residual_ids) <= issues:
            raise ValueError("defeito sem evidência disponível")
        issue_kinds = {item.issue_id: item.kind for item in retrieval.issues}
        if any(issue_kinds[item] != IssueKind.HISTORICAL_UNCERTAINTY for item in self.residual_ids):
            raise ValueError("risco residual sem o tipo de incerteza correspondente")
        if self.selected_occurrence_id is not None:
            selected = candidates[self.selected_candidate_id]
            if self.selected_occurrence_id not in {
                item.occurrence_id for item in selected.occurrences
            }:
                raise ValueError("via selecionada de outro candidato")


class IdentificationVerifier(Protocol):
    def verify(
        self, request: Request, interpretation: InterpretedRequest, retrieval: RetrievalResult
    ) -> IdentificationResult:
        """Verifica estado, via, centro, lacunas e hipóteses, de forma determinística."""
        ...
