"""Perfil único de decisão contextual e revisão usada na retomada."""

from enum import StrEnum
from os import environ


class OperationalMode(StrEnum):
    CONTEXTUAL = "contextual"


ENV_MODE = "OLX_MODO_OPERACIONAL"
POLICY_REVISION = "CONTEXTUAL-1.0"


def resolve_mode(value: str | OperationalMode | None = None) -> OperationalMode:
    for configured in (value, environ.get(ENV_MODE)):
        if configured is not None and configured != OperationalMode.CONTEXTUAL:
            raise ValueError("modo_nao_disponivel_no_artefato")
    return OperationalMode.CONTEXTUAL
