"""Modo operacional validado no backend. O perfil fixo é definido na montagem."""

from enum import StrEnum
from os import environ


class OperationalMode(StrEnum):
    PRINCIPAL = "principal"
    CONTINGENCY = "contingencia"


RELEASE_MODE: OperationalMode | None = None
ENV_MODE = "OLX_MODO_OPERACIONAL"
POLICY_REVISION = "PI-R-1.1"


def resolve_mode(value: str | OperationalMode | None = None) -> OperationalMode:
    environment = environ.get(ENV_MODE)
    requested = OperationalMode(value) if value is not None else None
    configured = OperationalMode(environment) if environment is not None else None
    if requested and configured and requested != configured:
        raise ValueError("modo_operacional_divergente")
    mode = requested or configured or RELEASE_MODE or OperationalMode.PRINCIPAL
    if RELEASE_MODE is not None and mode != RELEASE_MODE:
        raise ValueError("modo_nao_disponivel_no_artefato")
    return mode
