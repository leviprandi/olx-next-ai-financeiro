"""Composição do pipeline sobre um snapshot financeiro fixo."""

from pathlib import Path

from olx_finance.agent.inference import InferenceBackend
from olx_finance.agent.pipeline import AgentPipeline
from olx_finance.data.directory import SQLiteOrgDirectory
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.data.store import FinancialStore
from olx_finance.data.tools import BoundFinancialTools


def sqlite_pipeline(store: FinancialStore, backend: InferenceBackend) -> AgentPipeline:
    retrieval = SQLiteRetrieval(store)
    directory = SQLiteOrgDirectory(store)
    return AgentPipeline(
        backend=backend,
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
    store.expected_snapshot = store.snapshot()
    path = store.path
    if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("snapshot financeiro com journal ativo")
    return store
