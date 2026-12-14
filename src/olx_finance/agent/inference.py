"""Adaptador de inferência local (D09): Ollama em loopback, modelo e digest verificados.

O adaptador só fala com ``127.0.0.1``: sem resolução de nomes, proxy, redirecionamento ou
fallback para serviços remotos. A identidade do modelo (tag, digest completo, quantização
e ausência de origem remota) é conferida antes da primeira chamada.
"""

import http.client
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class InferenceError(RuntimeError):
    """Falha de transporte, timeout, resposta inválida ou modelo divergente."""


class InferenceSettings(BaseModel):
    """Configuração comparável com o benchmark do Pacote 0 (temperatura 0, seed 42)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    port: int = Field(default=11434, ge=1024, le=65535)
    model: str
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    context: int = Field(default=2048, ge=512, le=32768)
    max_tokens: int = Field(default=384, ge=16, le=4096)
    timeout_s: float = Field(default=120.0, gt=0, le=600)
    think: bool = False
    seed: int = 42
    keep_alive: str = "15m"
    quantization: str = "Q4_K_M"


@dataclass(frozen=True)
class ChatReply:
    content: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


class InferenceBackend(Protocol):
    def chat(self, system: str, user: str, schema: dict[str, Any]) -> ChatReply:
        """Uma chamada com saída restrita ao schema JSON informado."""
        ...


def _local_call(
    port: int, path: str, data: dict[str, Any] | None, timeout: float
) -> dict[str, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        connection.request(
            "GET" if data is None else "POST", path, body, {"Content-Type": "application/json"}
        )
        response = connection.getresponse()
        payload = response.read(16 * 1024 * 1024)
        if response.status != 200:
            raise InferenceError(f"Ollama HTTP {response.status}")
        return json.loads(payload)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise InferenceError(type(error).__name__) from None
    finally:
        connection.close()


class OllamaBackend:
    def __init__(self, settings: InferenceSettings, *, verify: bool = True) -> None:
        if not re.fullmatch(r"[\w./-]+:[\w.-]+", settings.model) or "cloud" in settings.model:
            raise InferenceError("tag de modelo local explícita é obrigatória")
        self.settings = settings
        self.verified: dict[str, Any] | None = None
        if verify:
            self.verified = self.verify_model()

    def verify_model(self) -> dict[str, Any]:
        s = self.settings
        models = _local_call(s.port, "/api/tags", None, 5)["models"]
        entry = next((m for m in models if m.get("name") == s.model), None)
        if entry is None or entry.get("digest") != s.digest:
            raise InferenceError("tag/digest local divergente")
        if entry.get("remote_model") or entry.get("remote_host"):
            raise InferenceError("modelo remoto")
        details = _local_call(s.port, "/api/show", {"model": s.model}, 5)
        if details.get("remote_model") or details.get("remote_host"):
            raise InferenceError("modelo remoto")
        if not details.get("model_info") or (
            details.get("details", {}).get("quantization_level") != s.quantization
        ):
            raise InferenceError("modelo sem metadados locais ou quantização divergente")
        return details

    def chat(self, system: str, user: str, schema: dict[str, Any]) -> ChatReply:
        s = self.settings
        started = time.perf_counter()
        raw = _local_call(
            s.port,
            "/api/chat",
            {
                "model": s.model,
                "stream": False,
                "think": s.think,
                "keep_alive": s.keep_alive,
                "format": schema,
                "options": {
                    "temperature": 0,
                    "seed": s.seed,
                    "num_ctx": s.context,
                    "num_predict": s.max_tokens,
                },
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            s.timeout_s,
        )
        try:
            content = raw["message"]["content"]
        except KeyError, TypeError:
            raise InferenceError("resposta sem conteúdo") from None
        if not isinstance(content, str):
            raise InferenceError("resposta sem conteúdo")
        return ChatReply(
            content=content,
            prompt_tokens=int(raw.get("prompt_eval_count", 0) or 0),
            output_tokens=int(raw.get("eval_count", 0) or 0),
            seconds=time.perf_counter() - started,
            raw={k: v for k, v in raw.items() if k != "message"},
        )


class ScriptedBackend:
    """Backend determinístico para testes: devolve respostas pré-definidas em ordem."""

    def __init__(self, replies: list[str] | tuple[str, ...]) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def chat(self, system: str, user: str, schema: dict[str, Any]) -> ChatReply:
        self.calls.append((system, user))
        if not self.replies:
            raise InferenceError("sem resposta programada")
        item = self.replies.pop(0)
        if item.startswith("!"):
            raise InferenceError(item[1:])
        return ChatReply(content=item)
