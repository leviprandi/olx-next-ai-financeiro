from datetime import date
from enum import StrEnum
from typing import Annotated, Protocol, Self

from pydantic import Field, model_validator

from .interpretation import Contract, InterpretedRequest, Text
from .request import Request


class Quality(StrEnum):
    PRESENT = "present"
    ORIGINAL_ABSENT = "original_absent"
    ORIGINAL_EMPTY = "original_empty"
    INVALID = "invalid"
    PARSE_FAILED = "parse_failed"
    UNKNOWN_TRUNCATED = "unknown_truncated"


class SourceState(StrEnum):
    INTACT = "integra"
    RECOVERED_VALIDATED = "recuperada_validada"
    QUARANTINED = "quarentena"


class SourceRef(Contract):
    file_id: Text
    position: Text
    state: SourceState


class FieldFact[T](Contract):
    quality: Quality
    value: T | None = None
    original: str | None = None
    transformation: Text | None = None

    @model_validator(mode="after")
    def verified_value(self) -> Self:
        if (self.quality == Quality.PRESENT) != (self.value is not None):
            raise ValueError("valor normalizado requer qualidade presente")
        return self


class PaymentOccurrence(Contract):
    occurrence_id: Text
    source: SourceRef
    protocol: FieldFact[Text]
    supplier_id: FieldFact[Text]
    payment_date: FieldFact[date]
    amount_cents: FieldFact[int]
    cost_center: FieldFact[Text]
    copy_number: FieldFact[Annotated[int, Field(gt=0)]]


class IssueKind(StrEnum):
    SOURCE_UNAVAILABLE = "fonte_indisponivel"
    INVALID_FIELD = "campo_invalido"
    UNPARSED_FRAGMENT = "trecho_nao_segmentado"
    MATERIAL_CONFLICT = "conflito_material"
    LOOKUP_FAILURE = "falha_consulta"
    HISTORICAL_UNCERTAINTY = "risco_historico_delimitado"
    VERIFIED_DUPLICATE = "duplicata_verificada"


class DataIssue(Contract):
    issue_id: Text
    kind: IssueKind
    source: SourceRef | None = None
    scope: Text | None = None
    affected_fields: tuple[Text, ...] = ()


class PaymentCandidate(Contract):
    candidate_id: Text
    protocol: Text | None = None
    occurrences: tuple[PaymentOccurrence, ...] = Field(min_length=1)
    issue_ids: tuple[Text, ...] = ()

    @model_validator(mode="after")
    def consistent_occurrences(self) -> Self:
        if len({item.occurrence_id for item in self.occurrences}) != len(self.occurrences):
            raise ValueError("ocorrências repetidas")
        protocols = {item.protocol.value for item in self.occurrences if item.protocol.value}
        if protocols and protocols != {self.protocol}:
            raise ValueError("protocolos verificados divergentes")
        if self.protocol is not None and self.protocol not in protocols:
            raise ValueError("protocolo precisa de ocorrência com evidência")
        if self.protocol is None and len(self.occurrences) != 1:
            raise ValueError("sem protocolo verificável não se pode agrupar ocorrências")
        return self


class CoverageStatus(StrEnum):
    EXECUTED = "executada"
    FAILED = "falhou"
    PENDING = "pendente"
    NOT_APPLICABLE = "nao_aplicavel"


class QueryParameter(Contract):
    name: Text
    value: str | int | date


class CoverageRecord(Contract):
    request_id: Text
    query: Text
    query_version: Text
    required: bool
    parameters: tuple[QueryParameter, ...]
    status: CoverageStatus
    reason: Text | None = None
    candidate_count: Annotated[int, Field(ge=0)] | None = None
    candidate_ids: tuple[Text, ...] = ()
    issue_ids: tuple[Text, ...] = ()
    snapshot: Text
    duration_ms: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def status_details(self) -> Self:
        if self.status == CoverageStatus.EXECUTED:
            if self.candidate_count != len(set(self.candidate_ids)) or self.duration_ms is None:
                raise ValueError("consulta executada exige duração e contagem coerente")
            if self.candidate_count != len(self.candidate_ids):
                raise ValueError("referências repetidas em cobertura")
        elif self.reason is None or self.candidate_count is not None or self.candidate_ids:
            raise ValueError("consulta incompleta exige motivo e não certifica resultados")
        return self


class RetrievalResult(Contract):
    request_id: Text
    snapshot: Text
    candidates: tuple[PaymentCandidate, ...]
    issues: tuple[DataIssue, ...]
    coverage: tuple[CoverageRecord, ...]

    @model_validator(mode="after")
    def coherent_scope(self) -> Self:
        candidates = {item.candidate_id for item in self.candidates}
        issues = {item.issue_id for item in self.issues}
        if len(candidates) != len(self.candidates) or len(issues) != len(self.issues):
            raise ValueError("identificadores repetidos")
        protocols = [item.protocol for item in self.candidates if item.protocol is not None]
        if len(set(protocols)) != len(protocols):
            raise ValueError("candidato lógico repetido para o mesmo protocolo")
        for item in self.coverage:
            if item.snapshot != self.snapshot or item.request_id != self.request_id:
                raise ValueError("cobertura pertence a outro pedido ou snapshot")
            if not set(item.candidate_ids) <= candidates or not set(item.issue_ids) <= issues:
                raise ValueError("referência de cobertura sem evidência disponível")
        for candidate in self.candidates:
            if not set(candidate.issue_ids) <= issues:
                raise ValueError("defeito do candidato sem registro disponível")
        return self


class PaymentRetrieval(Protocol):
    def retrieve(self, request: Request, interpretation: InterpretedRequest) -> RetrievalResult:
        """Executa o plano obrigatório e retorna o conjunto interno integral."""
        ...
