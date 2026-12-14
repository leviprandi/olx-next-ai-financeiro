from datetime import datetime
from enum import StrEnum
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import model_validator

from .interpretation import Contract, Text

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


class Channel(StrEnum):
    CSV = "csv"
    SLACK = "slack"
    EMAIL = "eml"


class IdentityStatus(StrEnum):
    RESOLVED = "resolvida"
    UNKNOWN = "desconhecida"
    CONFLICTING = "conflitante"


class RequesterContext(Contract):
    channel: Channel
    sender_id: Text | None  # Identificador assertado pelo adaptador do canal.
    reference_at: datetime
    identity_status: IdentityStatus
    requester_id: Text | None = None
    department_id: Text | None = None

    @model_validator(mode="after")
    def trustworthy_context(self) -> Self:
        if self.reference_at.utcoffset() is None:
            raise ValueError("referência temporal exige fuso")
        if self.identity_status == IdentityStatus.RESOLVED:
            if not all((self.sender_id, self.requester_id, self.department_id)):
                raise ValueError("identidade resolvida exige remetente e cadastro")
        elif self.requester_id is not None or self.department_id is not None:
            raise ValueError("identidade não resolvida não pode receber atributos cadastrais")
        return self

    @property
    def local_reference_at(self) -> datetime:
        return self.reference_at.astimezone(SAO_PAULO)


class Request(Contract):
    request_id: Text
    text: str
    requester: RequesterContext
