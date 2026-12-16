"""Composição do pipeline sobre um snapshot financeiro fixo."""

import hashlib
import re
from pathlib import Path

from olx_finance.agent.inference import InferenceBackend
from olx_finance.agent.limits import AgentLimits
from olx_finance.agent.openrouter import OpenRouterBackend
from olx_finance.agent.pipeline import AgentPipeline
from olx_finance.data.directory import SQLiteOrgDirectory
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.data.store import (
    EXCEPTION_INVENTORY_VERSION,
    INGESTION_VERSION,
    MAX_FILE,
    SCHEMA_VERSION,
    FinancialStore,
    check_integrity,
    opaque,
    packed,
    paths,
)
from olx_finance.data.tools import BoundFinancialTools
from olx_finance.policy.mode import OperationalMode


def sqlite_pipeline(
    store: FinancialStore,
    backend: InferenceBackend,
    *,
    mode: OperationalMode | str | None = None,
    document_search: bool = False,
    investigation_enabled: bool = True,
) -> AgentPipeline:
    native = isinstance(backend, OpenRouterBackend)
    retrieval = SQLiteRetrieval(
        store, document_search=document_search or native or not investigation_enabled
    )
    directory = SQLiteOrgDirectory(store)
    return AgentPipeline(
        backend=backend,
        limits=AgentLimits(tools_per_turn=2) if native else None,
        mode=mode,
        investigation_enabled=investigation_enabled,
        retrieval=retrieval,
        directory=directory,
        tools_factory=lambda request, interpretation, result: BoundFinancialTools(
            retrieval, request, interpretation, result
        ),
        file_name=directory.file_name,
    )


def load_readonly_snapshot(path: Path) -> FinancialStore:
    """Abra o snapshot fechado e confira sua versão antes de iniciar o lote."""
    store = FinancialStore(path)
    path = store.path
    if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("snapshot financeiro com journal ativo")
    store.expected_snapshot = store.snapshot()
    return store


def validate_snapshot(store: FinancialStore, root: Path, encodings: dict | None = None) -> dict:
    """Confronte o snapshot publicado com as origens sem executar os parsers."""
    with store.read() as db:
        if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
            raise ValueError("modo_journal_financeiro_incompativel")
        check_integrity(db)
        metadata = dict(db.execute("SELECT key,value FROM metadata"))
        if metadata.get("ingestion") != INGESTION_VERSION or not re.fullmatch(
            r"snap-[a-f0-9]{64}", metadata.get("snapshot", "")
        ):
            raise ValueError("versao_ou_identificador_snapshot_incompativel")
        manifest = db.execute("SELECT path,kind,sha256,bytes FROM sources ORDER BY path").fetchall()
        expected = {(path, kind): (digest, size) for path, kind, digest, size in manifest}
        unavailable = db.execute(
            "SELECT file_id,code FROM issues WHERE occurrence_id IS NULL "
            "AND json_extract(payload,'$.kind')='fonte_indisponivel' ORDER BY file_id,code"
        ).fetchall()
        if metadata["snapshot"] != opaque(
            "snap",
            str(SCHEMA_VERSION),
            INGESTION_VERSION,
            EXCEPTION_INVENTORY_VERSION,
            packed(encodings or {}),
            packed(manifest),
            packed(unavailable),
        ):
            raise ValueError("hash_snapshot_ou_codificacoes_divergentes")
        if metadata.get("schema") != str(SCHEMA_VERSION) or not expected:
            raise ValueError("inventario_snapshot_ausente")
    observed = {}
    for kind, path, _ in paths(root):
        relative = path.relative_to(root)
        facts = (None, None)
        if not path.is_symlink() and not any(
            parent.is_symlink() for parent in path.parents if parent.is_relative_to(root)
        ):
            try:
                with path.open("rb") as handle:
                    size = handle.seek(0, 2)
                    handle.seek(0)
                    if size <= MAX_FILE:
                        facts = (hashlib.file_digest(handle, "sha256").hexdigest(), size)
            except OSError:
                pass
        observed[(relative.as_posix(), kind)] = facts
    if observed != expected:
        raise ValueError("origens_divergentes_do_snapshot")
    return {
        "integridade": "verificada",
        "snapshot_sha256": metadata["snapshot"].removeprefix("snap-"),
        "schema": metadata["schema"],
        "ingestao": metadata["ingestion"],
        "inventario_excecoes": metadata["exception_inventory"],
        "origens_conferidas": len(observed),
        "origens_sem_hash": sum(digest is None for digest, _ in observed.values()),
        "journal": "delete",
        "publicacao_atomica": "snapshot_presente",
        "origem": "inventario_financeiro_local",
    }
