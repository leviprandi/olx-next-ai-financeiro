"""Persistência, checkpoints, retomada, idempotência e exportação (D25)."""

import json

import pytest

from olx_finance.agent.inference import ScriptedBackend
from olx_finance.agent.pipeline import AgentPipeline
from olx_finance.contracts.policy import CSV_HEADER
from olx_finance.execution.runner import BatchRunner, ExportError, export_csv
from olx_finance.execution.store import ConfigurationMismatch, ExecutionStore
from tests.p1b.helpers import DIRECTORY, candidate, make_request, retrieval
from tests.p1b.test_pipeline import RecordingTools

CONFIG = {"modelo": "m", "prompt": "1b-1", "limites": {"a": 1}}


def reply(i):
    return json.dumps({"i": "comprovante", "m": [{"f": "protocolo", "l": f"SYN-{i}"}]})


class CountingRetrieval:
    """Cobre qualquer protocolo; 'SYN-3' explode uma vez para simular interrupção."""

    def __init__(self, explode_once=None):
        self.explode_once, self.calls = explode_once, []

    def retrieve(self, request, interpretation):
        token = interpretation.mentions[0].literal
        self.calls.append(token)
        if token == self.explode_once:
            self.explode_once = None
            raise KeyboardInterrupt  # processo interrompido no meio
        n = token.split("-")[1]
        return retrieval(
            [
                candidate(
                    f"c{n}",
                    protocol=token,
                    occurrences=(
                        __import__("tests.p1b.helpers", fromlist=["occurrence"]).occurrence(
                            f"o{n}", token
                        ),
                    ),
                )
            ],
            rid=request.request_id,
        )


def build(tmp_path, retr, backend):
    store = ExecutionStore(tmp_path / "execucao.db", CONFIG)
    pipe = AgentPipeline(
        backend=backend, retrieval=retr, tools=RecordingTools(), directory=DIRECTORY
    )
    runner = BatchRunner(store, pipe, lambda rid: make_request(f"Quero SYN-{rid[1:]}.", rid=rid))
    return store, runner


def test_batch_completes_each_request_once_and_exports(tmp_path):
    store, runner = build(
        tmp_path, CountingRetrieval(), ScriptedBackend([reply(i) for i in (1, 2, 3)])
    )
    assert store.enqueue(["p1", "p2", "p3"]) == 3
    assert store.enqueue(["p1", "p2", "p3"]) == 0  # idempotente
    assert runner.run() == {"concluido": 3}
    assert runner.run() == {"concluido": 3}
    out = tmp_path / "predicoes.csv"
    assert export_csv(store, {"p1", "p2", "p3"}, out) == 3
    import csv

    with out.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert tuple(rows[0]) == CSV_HEADER and len(rows) == 4
    assert all(len(row) == 6 for row in rows)


def test_export_refuses_missing_extra_or_wrong_ids(tmp_path):
    store, runner = build(tmp_path, CountingRetrieval(), ScriptedBackend([reply(1)]))
    store.enqueue(["p1"])
    runner.run()
    with pytest.raises(ExportError):
        export_csv(store, {"p1", "p2"}, tmp_path / "x.csv")
    with pytest.raises(ExportError):
        export_csv(store, set(), tmp_path / "x.csv")
    assert not (tmp_path / "x.csv").exists()


def test_interrupted_run_resumes_without_duplicates_and_reuses_checkpoint(tmp_path):
    retr = CountingRetrieval(explode_once="SYN-3")
    backend = ScriptedBackend([reply(1), reply(2), reply(3), reply(4)])
    store, runner = build(tmp_path, retr, backend)
    store.enqueue(["p1", "p2", "p3", "p4"])
    with pytest.raises(KeyboardInterrupt):
        runner.run()
    assert store.counts() == {"concluido": 2, "processando": 1, "pendente": 1}
    assert store.get_checkpoint("p3", "interpretacao") is not None
    store.close()
    # Novo processo: o banco é reaberto, interrompidos voltam à fila.
    store2, runner2 = build(tmp_path, retr, backend)
    assert store2.counts() == {"concluido": 2, "pendente": 2}
    calls_before = len(backend.calls)
    runner2.run()
    assert store2.counts() == {"concluido": 4}
    assert (
        len(backend.calls) - calls_before == 1
    )  # p3 reutilizou a interpretação salva; só p4 chamou o LLM
    assert len(store2.results()) == 4


def test_failure_in_one_request_does_not_stop_batch_and_is_recorded_safely(tmp_path):
    class Bad(CountingRetrieval):
        def retrieve(self, request, interpretation):
            if request.request_id == "p2":
                raise RuntimeError("segredo-do-registro")
            return super().retrieve(request, interpretation)

    store, runner = build(tmp_path, Bad(), ScriptedBackend([reply(i) for i in (1, 2, 3)]))
    store.enqueue(["p1", "p2", "p3"])
    counts = runner.run()
    assert counts["concluido"] + counts.get("falha", 0) == 3
    rows = {r.request_id: r for r in store.results()}
    assert set(rows) == {"p1", "p2", "p3"}
    assert rows["p2"].acao == "escalar" and rows["p2"].protocolo == ""
    dump = " ".join(str(r) for r in store.db.execute("SELECT audit FROM results"))
    assert "segredo-do-registro" not in dump  # só o tipo da falha, nunca o conteúdo


def test_changed_configuration_is_refused_unless_explicitly_allowed(tmp_path):
    ExecutionStore(tmp_path / "execucao.db", CONFIG).close()
    with pytest.raises(ConfigurationMismatch):
        ExecutionStore(tmp_path / "execucao.db", {**CONFIG, "prompt": "1b-2"})
    ExecutionStore(tmp_path / "execucao.db", {**CONFIG, "prompt": "1b-2"}, allow_config_change=True)


def test_completed_result_is_never_overwritten(tmp_path):
    store, runner = build(tmp_path, CountingRetrieval(), ScriptedBackend([reply(1), reply(9)]))
    store.enqueue(["p1"])
    runner.run()
    before = store.results()
    store.db.execute("UPDATE requests SET state='pendente' WHERE request_id='p1'")
    runner.run()
    assert store.results() == before
