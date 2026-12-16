from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, StringConstraints, model_validator

from .interpretation import Contract, Text
from .policy import AuthorizationResult, AuthorizationStatus
from .request import IdentityStatus, RequesterContext
from .retrieval import CoverageRecord, DataIssue, PaymentCandidate, PaymentOccurrence
from .verification import IdentificationResult, InvestigationLead

Token = Annotated[Text, StringConstraints(max_length=256)]


class ToolName(StrEnum):
    RESOLVE_SUPPLIER = "resolver_fornecedor"
    SEARCH_PAYMENTS = "buscar_pagamentos"
    LOOKUP_OCCURRENCES = "consultar_ocorrencias"
    LOOKUP_GAPS = "consultar_lacunas"


class SupplierArgs(Contract):
    mention: Token


class PaymentSearchArgs(Contract):
    protocol: Token | None = None
    supplier_ref: Token | None = None
    from_date: date | None = None
    to_date: date | None = None
    min_cents: int | None = None
    max_cents: int | None = None

    @model_validator(mode="after")
    def bounded_search(self) -> Self:
        pairs = ((self.from_date, self.to_date), (self.min_cents, self.max_cents))
        for lower, upper in pairs:
            if (lower is None) != (upper is None) or (
                lower is not None and upper is not None and lower > upper
            ):
                raise ValueError("intervalo deve ser fechado e em ordem")
        if not any((self.protocol, self.supplier_ref, self.from_date, self.min_cents is not None)):
            raise ValueError("consulta exige pelo menos um indício estruturado")
        return self


class DocumentSearchArgs(Contract):
    operador: Literal["OR"]
    campos: Annotated[
        list[Literal["fornecedor", "cnpj", "data", "valor"]], Field(min_length=1, max_length=4)
    ]


class OccurrenceArgs(Contract):
    candidate_ref: Token


class GapArgs(Contract):
    hypothesis_ref: Token


ARGUMENT_MODELS = {
    ToolName.RESOLVE_SUPPLIER: SupplierArgs,
    ToolName.SEARCH_PAYMENTS: PaymentSearchArgs,
    ToolName.LOOKUP_OCCURRENCES: OccurrenceArgs,
    ToolName.LOOKUP_GAPS: GapArgs,
}


class ToolContext(Contract):
    request_id: Text
    requester: RequesterContext
    snapshot: Text
    evidence_refs: tuple[Text, ...]


class SupplierHypothesis(Contract):
    supplier_id: Text
    evidence_ref: Text


class InternalToolResult(Contract):
    candidates: tuple[PaymentCandidate, ...] = ()
    occurrences: tuple[PaymentOccurrence, ...] = ()
    suppliers: tuple[SupplierHypothesis, ...] = ()
    issues: tuple[DataIssue, ...] = ()
    coverage: tuple[CoverageRecord, ...] = ()


class FinancialTools(Protocol):
    """Backend valida indícios, referências e escopo antes de consultar."""

    def resolver_fornecedor(self, args: SupplierArgs, ctx: ToolContext) -> InternalToolResult: ...

    def buscar_pagamentos(
        self, args: PaymentSearchArgs, ctx: ToolContext
    ) -> InternalToolResult: ...

    def consultar_ocorrencias(
        self, args: OccurrenceArgs, ctx: ToolContext
    ) -> InternalToolResult: ...

    def consultar_lacunas(self, args: GapArgs, ctx: ToolContext) -> InternalToolResult: ...


class LLMSummary(Contract):
    """Somente referências opacas e atributos verificados do pagamento autorizado."""

    candidate_ref: Token
    payment_date: date | None
    amount_cents: int | None


class LLMToolView(Contract):
    summaries: tuple[LLMSummary, ...] = Field(default=(), max_length=20)

    @property
    def inconclusive(self) -> bool:
        return not self.summaries


class AuthorizedSummary(Contract):
    """Evidência restrita e resumo montado pelo backend no mesmo escopo."""

    candidate_id: Text
    summary: LLMSummary
    authorization: AuthorizationResult


def project_tool_view(
    ctx: ToolContext, entries: tuple[AuthorizedSummary, ...], *, limit: int = 20
) -> LLMToolView:
    if not 1 <= limit <= 20:
        raise ValueError("limite fora do orçamento do contrato")
    if ctx.requester.identity_status != IdentityStatus.RESOLVED:
        return LLMToolView()
    summaries = []
    for entry in entries:
        auth = entry.authorization
        if (
            auth.status == AuthorizationStatus.ALLOWED
            and auth.candidate_id == entry.candidate_id
            and auth.request_id == ctx.request_id
            and auth.snapshot == ctx.snapshot
        ):
            summaries.append(entry.summary)
            if len(summaries) == limit:
                break
    return LLMToolView(summaries=tuple(summaries))


class InvestigationBudget(Contract):
    turns_left: Annotated[int, Field(ge=0, le=4)]
    attempts_left: Annotated[int, Field(ge=0, le=4)]
    consecutive_no_progress: Annotated[int, Field(ge=0, le=2)]


class InvestigationOpportunity(Contract):
    lead: InvestigationLead
    operation: ToolName


class InvestigationRouter(Protocol):
    def choose(
        self,
        identification: IdentificationResult,
        *,
        permitted_opportunities: tuple[InvestigationOpportunity, ...],
        budget: InvestigationBudget,
        decision_grounded: bool,
    ) -> InvestigationOpportunity | None:
        """Só retorna motivo comprovado com operação útil e permitida, dentro do orçamento.

        O backend encerra quando já há decisão fundamentada, falta autorização ou
        não resta chance concreta de progresso. Confiança do LLM não é entrada.
        """
        ...
