"""Protocolo nativo. As mensagens do provedor nunca são reescritas."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from olx_finance.contracts.interpretation import Contract

from .inference import InferenceError

SKILL = Path(__file__).with_name("investigador_skill.md")
REFERENCE_SHA256 = "9ff510fabb92cde254833e1f386d272ef23c6ea6ac41cf79ebbe38fbcd3ac20e"
ID = re.compile(r"[\w.-]{1,256}", re.ASCII)


def load_skill() -> tuple[str, str]:
    content = SKILL.read_bytes()
    return content.decode(), hashlib.sha256(content).hexdigest()


@dataclass(frozen=True)
class NativeCall:
    identifier: str
    name: str
    arguments: str


def tool_calls(message: dict) -> tuple[NativeCall, ...]:
    raw = message.get("tool_calls") or []
    if not isinstance(raw, list):
        raise InferenceError("tool_calls inválido")
    result, ids = [], set()
    for entry in raw:
        try:
            identifier = entry["id"]
            function = entry["function"]
            name, arguments = function["name"], function["arguments"]
            valid = (
                entry["type"] == "function"
                and ID.fullmatch(identifier)
                and identifier not in ids
                and isinstance(name, str)
                and isinstance(arguments, str)
                and len(arguments) <= 4096
            )
        except KeyError, TypeError:
            valid = False
        if not valid:
            raise InferenceError("chamada nativa inválida")
        ids.add(identifier)
        result.append(NativeCall(identifier, name, arguments))
    return tuple(result)


def tool_message(call: NativeCall, value: dict) -> dict:
    return {
        "role": "tool",
        "tool_call_id": call.identifier,
        "content": json.dumps(value, ensure_ascii=False),
    }


def function_tool(name: str, description: str, parameters: dict) -> dict:
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


class Conflict(Contract):
    evidencia_id: str
    motivo: str = Field(min_length=1, max_length=300)


class Conclusion(Contract):
    tipo: Literal["conclusao"]
    candidato: str | None
    via_preferida: str | None
    evidencias: list[str] = Field(max_length=12)
    conflitos: list[Conflict] = Field(max_length=12)
    informacoes_faltantes: list[Literal["data", "valor", "fornecedor", "protocolo"]] = Field(
        max_length=4
    )
    estado: Literal["identificado", "ambiguo", "inconclusivo", "nao_encontrado"]
    motivo: str = Field(min_length=1, max_length=520)

    def verify(self, visible: set[str], *, candidate_refs: dict[str, str]) -> None:
        refs = {*self.evidencias, *(issue.evidencia_id for issue in self.conflitos)}
        refs.update(item for item in (self.candidato, self.via_preferida) if item)
        if not refs <= visible or (self.candidato and self.candidato not in candidate_refs):
            raise InferenceError("conclusão cita evidência fora do pedido")
        if self.via_preferida is not None:
            raise InferenceError("via não foi divulgada neste perfil")
