import re
import unicodedata
from enum import StrEnum
from typing import Self

from pydantic import model_validator

from .interpretation import Clue, Contract, Text


class AuthorizationStatus(StrEnum):
    ALLOWED = "permitida"
    DENIED = "negada"
    INDETERMINATE = "indeterminada"


class AuthorizationResult(Contract):
    request_id: Text
    snapshot: Text
    candidate_id: Text
    status: AuthorizationStatus
    reason: Text
    rule: Text | None = None


class Action(StrEnum):
    SEND = "enviar"
    CLARIFY = "pedir_informacao"
    ESCALATE = "escalar"


class DecisionReason(StrEnum):
    AUTHORIZED = "ENVIO_AUTORIZADO"
    CLARIFICATION = "INFORMACAO_INSUFICIENTE"
    AMBIGUITY = "PAGAMENTO_AMBIGUO"
    INVALID_IDENTITY = "IDENTIDADE_INVALIDA"
    ACCESS_DENIED = "ACESSO_NEGADO"
    ACCESS_UNDETERMINED = "AUTORIZACAO_INDETERMINADA"
    NO_MATCH = "SEM_CORRESPONDENCIA"
    CONFLICT = "CONFLITO_FINANCEIRO"
    QUALITY = "QUALIDADE_INSUFICIENTE"
    TECHNICAL_FAILURE = "FALHA_TECNICA"


class EvaluationReferences(Contract):
    """Apenas referências verificáveis cuja exposição é permitida por PRI-04/R2."""

    protocols: tuple[Text, ...] = ()
    file: Text | None = None

    @model_validator(mode="after")
    def file_requires_single_protocol(self) -> Self:
        if self.file is not None and len(self.protocols) != 1:
            raise ValueError("arquivo exige protocolo inequívoco")
        if (
            len(set(self.protocols)) != len(self.protocols)
            or any(sep in token for token in self.protocols for sep in ("|", "\n", "\r"))
            or "..." in self.protocols
        ):
            raise ValueError("protocolos individuais devem ser válidos e únicos")
        return self


class DecisionResult(Contract):
    request_id: Text
    action: Action
    reason: DecisionReason
    rule: Text | None = None
    references: EvaluationReferences
    clarification_field: Clue | None = None

    @model_validator(mode="after")
    def allowed_reference_shape(self) -> Self:
        if self.clarification_field is not None and (
            self.action != Action.CLARIFY
            or self.clarification_field not in (Clue.SUPPLIER, Clue.DATE, Clue.AMOUNT)
        ):
            raise ValueError("campo de esclarecimento inválido")
        if self.action == Action.SEND:
            if self.references.file is None or self.reason != DecisionReason.AUTHORIZED:
                raise ValueError("envio exige autorização e via rastreável")
        if self.action == Action.CLARIFY and self.references.file is not None:
            raise ValueError("pedido de informação não recebe arquivo")
        if self.action == Action.ESCALATE and len(self.references.protocols) > 1:
            raise ValueError("escalonamento não recebe lista de protocolos")
        if (
            self.action == Action.ESCALATE
            and self.references.protocols
            and self.reason
            not in {
                DecisionReason.ACCESS_DENIED,
                DecisionReason.ACCESS_UNDETERMINED,
                DecisionReason.CONFLICT,
                DecisionReason.QUALITY,
            }
        ):
            raise ValueError("referências de escalonamento fora do escopo de PRI-04/R2")
        return self


class PredictionRow(Contract):
    Id_pedido: Text
    acao: Action
    Protocolo: str
    Arquivo: str
    Justificativa: Text
    resposta_rascunho: Text

    @model_validator(mode="after")
    def csv_invariants(self) -> Self:
        fields = (self.Id_pedido, self.Protocolo, self.Arquivo, self.Justificativa)
        for field in (*fields, *self.resposta_rascunho.splitlines()):
            normalized = unicodedata.normalize("NFKC", field)
            if (
                field.startswith(("\t", "\n", "\r"))
                or re.match(r"[\s\ufeff]*[=+@-]", normalized)
                or "\x00" in field
            ):
                raise ValueError("célula CSV insegura")
        if any(re.search(r"[\r\n]", field) for field in fields):
            raise ValueError("quebra de linha fora do rascunho")
        if not self.resposta_rascunho.strip() or len(self.resposta_rascunho.splitlines()) > 5:
            raise ValueError("rascunho deve ter entre uma e cinco linhas")
        protocols = self.Protocolo.split(" | ") if self.Protocolo else []
        if self.Arquivo and len(protocols) != 1:
            raise ValueError("arquivo exige protocolo inequívoco")
        if self.acao == Action.SEND and (not self.Arquivo or not self.Protocolo):
            raise ValueError("envio exige protocolo e arquivo")
        if self.acao == Action.CLARIFY and self.Arquivo:
            raise ValueError("esclarecimento não recebe arquivo")
        if self.acao == Action.ESCALATE and len(protocols) > 1:
            raise ValueError("escalonamento não recebe lista de protocolos")
        if protocols:
            truncated = protocols[-1] == "..."
            listed = protocols[:-1] if truncated else protocols
            if (
                any(not item.strip() or "|" in item or item == "..." for item in listed)
                or len(set(listed)) != len(listed)
                or len(listed) > 6
                or (truncated and (self.acao != Action.CLARIFY or len(listed) != 6))
            ):
                raise ValueError("lista de protocolos inválida")
        return self


CSV_HEADER = tuple(PredictionRow.model_fields)
