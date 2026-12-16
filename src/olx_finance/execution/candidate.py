"""Identidade do candidato (v1.3): impede retomar um lote com código, limites ou Skill distintos.

A identidade entra na configuração congelada do ``ExecutionStore``: qualquer divergência na
reabertura levanta ``ConfigurationMismatch`` e nenhum resultado de outro candidato se mistura.
"""

import hashlib
from pathlib import Path

from olx_finance.agent.impediment import MAX_REQUEST_ATTEMPTS, PROVIDER_FAILURE_THRESHOLD
from olx_finance.agent.limits import AgentLimits

CANDIDATE = "olx-next-ai-v1.3"
SOURCE = Path(__file__).resolve().parents[1]


def source_digest(root: Path = SOURCE) -> str:
    """Hash determinístico dos arquivos Python do pacote (caminho relativo + bytes)."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def candidate_identity(*, skill_sha256: str, snapshot: str) -> dict:
    return {
        "candidato": CANDIDATE,
        "codigo_sha256": source_digest(),
        "limites": AgentLimits().model_dump(),
        "suspensao": {
            "falhas_consecutivas": PROVIDER_FAILURE_THRESHOLD,
            "tentativas_por_pedido": MAX_REQUEST_ATTEMPTS,
        },
        "skill_sha256": skill_sha256,
        "snapshot": snapshot,
    }
