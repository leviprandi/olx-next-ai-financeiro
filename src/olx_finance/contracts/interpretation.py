from enum import StrEnum
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, model_validator


def nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("texto não pode ser vazio")
    return value


Text = Annotated[
    str,
    StringConstraints(strip_whitespace=False, min_length=1),
    AfterValidator(nonblank),
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class Clue(StrEnum):
    PROTOCOL = "protocolo"
    SUPPLIER = "fornecedor"
    TAX_ID = "cnpj"
    DATE = "data"
    AMOUNT = "valor"
    COST_CENTER = "centro_custo"


class Precision(StrEnum):
    EXACT = "exata"
    APPROXIMATE = "aproximada"
    PARTIAL = "parcial"
    RELATIVE = "relativa"
    INFERRED = "inferida"


class MentionStatus(StrEnum):
    AFFIRMED = "afirmada"
    NEGATED = "negada"
    CORRECTED = "corrigida"
    ALTERNATIVE = "alternativa"


class Intent(StrEnum):
    RECEIPT = "comprovante"
    OTHER = "outra"
    UNCLEAR = "incerta"


class Mention(Contract):
    field: Clue
    literal: Text
    evidence: Text
    precision: Precision
    status: MentionStatus

    @model_validator(mode="after")
    def literal_in_evidence(self) -> Self:
        if not self.literal.strip() or self.literal not in self.evidence:
            raise ValueError("menção deve ser literal dentro da evidência")
        return self


class Ambiguity(Contract):
    field: Clue
    evidence: Text


class InterpretedRequest(Contract):
    intent: Intent
    mentions: tuple[Mention, ...]
    absent: tuple[Clue, ...]
    ambiguities: tuple[Ambiguity, ...]

    @model_validator(mode="after")
    def coherent_clues(self) -> Self:
        mentioned = {item.field for item in self.mentions}
        if set(self.absent) != set(Clue) - mentioned or len(set(self.absent)) != len(self.absent):
            raise ValueError("ausências devem cobrir os campos sem menção, sem repetição")
        if not {item.field for item in self.ambiguities}.issubset(mentioned):
            raise ValueError("ambiguidade deve referenciar um campo mencionado")
        return self

    def verify_evidence(self, source: str) -> None:
        for item in (*self.mentions, *self.ambiguities):
            if not item.evidence.strip() or item.evidence not in source:
                raise ValueError("evidência deve ser trecho contíguo do pedido")
