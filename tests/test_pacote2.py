import csv
import json
import sqlite3
from pathlib import Path

import pytest

from evaluation.pacote2_synthetic import P4, synthetic_store
from olx_finance.agent.inference import ScriptedBackend
from olx_finance.contracts.interpretation import Clue, MentionStatus
from olx_finance.contracts.policy import CSV_HEADER, Action, DecisionReason
from olx_finance.contracts.request import Channel
from olx_finance.data import retrieval
from olx_finance.data.store import FinancialStore, build
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import BatchRunner, export_csv
from olx_finance.execution.store import ExecutionStore
from tests.test_finance_data import (
    CENTER,
    P1,
    P2,
    P3,
    REFERENCE,
    TAX,
    TAX_OTHER,
    clue,
    search,
)


@pytest.fixture
def snapshot(tmp_path):
    return synthetic_store(tmp_path)


def request_for(store, *items, sender="um@example.test"):
    return search(*items, requester=store.requester(Channel.CSV, sender, REFERENCE))


def proposal(tool, **args):
    return json.dumps({"tool": tool, "args": args})


@pytest.mark.parametrize(
    "fields",
    [
        [clue(Clue.SUPPLIER, "Bosque Lunar")],
        [clue(Clue.TAX_ID, TAX_OTHER)],
        [clue(Clue.COST_CENTER, "CC-RH-02")],
        [clue(Clue.SUPPLIER, "Aurora Loja", status=MentionStatus.NEGATED)],
        [clue(Clue.TAX_ID, TAX, status=MentionStatus.NEGATED)],
        [clue(Clue.COST_CENTER, CENTER, status=MentionStatus.NEGATED)],
        [
            clue(Clue.SUPPLIER, "Aurora Loja", status=MentionStatus.CORRECTED),
            clue(Clue.SUPPLIER, "Bosque Lunar"),
        ],
        [clue(Clue.SUPPLIER, "Aurora Loja"), clue(Clue.SUPPLIER, "Bosque Lunar")],
        [
            clue(Clue.TAX_ID, TAX_OTHER, status=MentionStatus.ALTERNATIVE),
            clue(Clue.TAX_ID, "99000000900012", status=MentionStatus.ALTERNATIVE),
        ],
    ],
)
def test_explicit_incompatibility_blocks_send_even_with_exact_protocol(snapshot, fields):
    request, interpreted = request_for(snapshot, clue(Clue.PROTOCOL, P1), *fields)
    result = sqlite_pipeline(snapshot, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.NO_MATCH
    assert result.row.Protocolo == result.row.Arquivo == ""


def test_fast_path_accepts_alias_correction_exclusions_and_signed_amount(snapshot):
    request, interpreted = request_for(
        snapshot,
        clue(Clue.PROTOCOL, P1.replace("-", "")),
        clue(Clue.SUPPLIER, "Bosque Lunar", status=MentionStatus.CORRECTED),
        clue(Clue.SUPPLIER, "Aurora Loja"),
        clue(Clue.TAX_ID, TAX),
        clue(Clue.COST_CENTER, CENTER),
        clue(Clue.AMOUNT, "R$ 640,10"),
    )
    processed = sqlite_pipeline(snapshot, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    assert processed.row.acao == Action.SEND and processed.audit.path == "fast"
    assert processed.row.Protocolo == P1
    assert processed.row.Arquivo in {"fixa.txt", "misto.xml"}
    assert processed.audit.evidence["effective_center"]["center_id"] == CENTER
    assert processed.audit.evidence["selected_occurrence"]
    assert "conta-sintetica" not in processed.row.resposta_rascunho
    assert processed.audit.coverage


def test_real_tools_keep_mixed_candidates_inside_and_out_of_model_by_gate(snapshot):
    request, interpreted = request_for(
        snapshot,
        clue(Clue.SUPPLIER, "Aurora Píxel", status=MentionStatus.ALTERNATIVE),
        clue(Clue.SUPPLIER, "Bosque Lunar", status=MentionStatus.ALTERNATIVE),
        clue(Clue.AMOUNT, "R$ 150,00"),
    )
    backend = ScriptedBackend(
        [
            proposal("resolver_fornecedor", mention="Aurora Píxel"),
            proposal("buscar_pagamentos", supplier_ref="h1", min_cents=15000, max_cents=15000),
        ]
    )
    result = sqlite_pipeline(snapshot, backend).process(request, interpretation=interpreted)
    assert result.row.acao == Action.CLARIFY
    assert result.row.Protocolo == f"{P2} | {P3}"
    assert result.audit.tool_calls == ("resolver_fornecedor", "buscar_pagamentos")
    assert len(result.audit.evidence["plausible"]) == 2
    for _, payload in backend.calls:
        payload = json.loads(payload)
        assert payload["resumos_autorizados"] == []
        assert P2 not in json.dumps(payload) and TAX_OTHER not in json.dumps(payload)
    assert {item["query"] for item in result.audit.coverage if not item["required"]} == {
        "investigacao_fornecedor",
        "investigacao_pagamentos",
    }


def test_real_gap_stays_in_audit_and_blocks_send(snapshot):
    request, interpreted = request_for(snapshot, clue(Clue.PROTOCOL, P4))
    backend = ScriptedBackend([proposal("consultar_lacunas", hypothesis_ref="g1")])
    result = sqlite_pipeline(snapshot, backend).process(request, interpretation=interpreted)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.tool_calls == ("consultar_lacunas",)
    assert result.decision.reason == DecisionReason.ACCESS_UNDETERMINED
    assert result.audit.evidence["issues"][0]["affected_fields"] == ["cost_center"]
    assert any(item["scope"] == f"protocolo:{P4}" for item in result.audit.evidence["issues"])


def test_real_occurrence_lookup_preserves_material_conflict(snapshot):
    root = snapshot.path.parent / "origens"
    file = root / "comprovantes/xml/misto.xml"
    file.write_text(file.read_text().replace('vlr="-640.10"', 'vlr="-641.10"'))
    conflict_store = FinancialStore(snapshot.path.with_name("conflito.db"))
    build(root, conflict_store.path)
    request, interpreted = request_for(conflict_store, clue(Clue.PROTOCOL, P1))
    backend = ScriptedBackend([proposal("consultar_ocorrencias", candidate_ref="c1")])
    result = sqlite_pipeline(conflict_store, backend).process(request, interpretation=interpreted)
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.CONFLICT
    assert result.audit.tool_calls == ("consultar_ocorrencias",)
    assert result.audit.evidence["conflicts"]
    payload = json.loads(backend.calls[0][1])
    assert payload["resumos_autorizados"] == [] and payload["referencias"]["pagamentos"] == ["c1"]


def test_failed_query_and_unverified_evidence_cannot_produce_send(snapshot, monkeypatch):
    request, interpreted = request_for(snapshot, clue(Clue.PROTOCOL, P1))
    pipeline = sqlite_pipeline(snapshot, ScriptedBackend([]))

    def fail(*_):
        raise sqlite3.OperationalError("synthetic detail")

    monkeypatch.setattr(retrieval, "candidate_ids", fail)
    processed = pipeline.process(request, interpretation=interpreted)
    assert processed.row.acao == Action.ESCALATE
    assert any(
        item["status"] == "falhou" and item["issue_ids"] for item in processed.audit.coverage
    )
    absent_evidence = request.model_copy(update={"text": "Pedido sem o indício."})
    result = pipeline.process(absent_evidence, interpretation=interpreted)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.failure == "ValueError"


def test_authorization_failure_escalates_with_no_financial_draft(snapshot, monkeypatch):
    request, interpreted = request_for(snapshot, clue(Clue.PROTOCOL, P1))
    pipeline = sqlite_pipeline(snapshot, ScriptedBackend([]))

    def fail(_):
        raise sqlite3.OperationalError("synthetic detail")

    monkeypatch.setattr(pipeline.directory, "center_owner", fail)
    result = pipeline.process(request, interpretation=interpreted)
    assert result.row.acao == result.decision.action == Action.ESCALATE
    assert result.decision.reason == DecisionReason.TECHNICAL_FAILURE
    assert "R$" not in result.row.resposta_rascunho
    assert result.audit.coverage


def test_restarts_real_pipeline_from_checkpoint_and_exports(snapshot, monkeypatch, tmp_path):
    request, _ = request_for(snapshot, clue(Clue.PROTOCOL, P1))
    reply = json.dumps({"i": "comprovante", "m": [{"f": "protocolo", "l": P1}]})
    pipeline = sqlite_pipeline(snapshot, ScriptedBackend(["{}", reply]))
    path = tmp_path / "execucao.db"
    config = {"snapshot": snapshot.snapshot()}
    retrieve = pipeline.retrieval.retrieve

    def interrupt(*_):
        raise KeyboardInterrupt

    run = ExecutionStore(path, config)
    try:
        run.enqueue([request.request_id])
        monkeypatch.setattr(pipeline.retrieval, "retrieve", interrupt)
        with pytest.raises(KeyboardInterrupt):
            BatchRunner(run, pipeline, lambda _: request).run()
        assert run.get_checkpoint(request.request_id, "interpretacao")
        assert run.counts() == {"processando": 1}
    finally:
        run.close()
    monkeypatch.setattr(pipeline.retrieval, "retrieve", retrieve)
    run = ExecutionStore(path, config)
    try:
        assert BatchRunner(run, pipeline, lambda _: request).run() == {"concluido": 1}
        evidence = json.loads(run.db.execute("SELECT audit FROM results").fetchone()[0])
        assert evidence["coverage"] and evidence["evidence"]["selected_occurrence"]
        output = tmp_path / "predicoes.csv"
        assert export_csv(run, {request.request_id}, output) == 1
        with Path(output).open() as handle:
            records = csv.reader(handle)
            assert tuple(next(records)) == CSV_HEADER
            (result,) = records
            assert result[1:3] == ["enviar", P1]
        assert len(pipeline.interpreter.backend.calls) == 2
    finally:
        run.close()


def test_automatic_recovery_of_omitted_cnpj_and_center_blocks_incompatible_send(snapshot):
    request, _ = request_for(snapshot, clue(Clue.PROTOCOL, P1))
    reply = json.dumps({"i": "comprovante", "m": [{"f": "protocolo", "l": P1}]})
    for qualifier in ("CNPJ 99000000900011", "centro cc-rh-02", "não é do CNPJ 99000000900010"):
        request = request.model_copy(update={"text": f"Comprovante {P1}, {qualifier}."})
        result = sqlite_pipeline(snapshot, ScriptedBackend([reply])).process(request)
        assert result.row.acao == Action.ESCALATE


def test_material_rejection_after_correction_cannot_use_partial_interpretation(snapshot):
    request, _ = request_for(snapshot, clue(Clue.PROTOCOL, P1))
    reply = json.dumps(
        {
            "i": "comprovante",
            "m": [
                {"f": "protocolo", "l": P1},
                {"f": "fornecedor", "l": "nome ausente"},
            ],
        }
    )
    result = sqlite_pipeline(snapshot, ScriptedBackend([reply, reply])).process(request)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.interpretation_attempts == 2
    assert result.audit.failure == "InterpretationFailure"


def test_execution_cannot_recover_an_active_workers_queue(tmp_path):
    path = tmp_path / "execucao.db"
    with pytest.raises(BlockingIOError):
        owner = ExecutionStore(path, {})
        try:
            owner.enqueue(["p1"])
            assert owner.claim() == "p1"
            try:
                ExecutionStore(path, {})
            finally:
                assert owner.counts() == {"processando": 1}
        finally:
            owner.close()
    restarted = ExecutionStore(path, {})
    try:
        assert restarted.counts() == {"pendente": 1}
    finally:
        restarted.close()


def test_all_denied_with_proven_boundary_and_payroll_for_rh(snapshot):
    rh = "dois@example.test"
    request, interpreted = request_for(
        snapshot,
        clue(Clue.PROTOCOL, P1, status=MentionStatus.ALTERNATIVE),
        clue(Clue.PROTOCOL, P3, status=MentionStatus.ALTERNATIVE),
        sender=rh,
    )
    backend = ScriptedBackend([])
    pipeline = sqlite_pipeline(snapshot, backend)
    denied = pipeline.process(request, interpretation=interpreted)
    assert denied.decision.reason == DecisionReason.ACCESS_DENIED
    assert denied.audit.evidence["proven_boundary"]
    assert len(denied.audit.evidence["plausible"]) == 2
    assert denied.row.Protocolo == denied.row.Arquivo == ""
    assert backend.calls == []
    request, interpreted = request_for(snapshot, clue(Clue.PROTOCOL, P2), sender=rh)
    payroll = pipeline.process(request, interpretation=interpreted)
    assert payroll.row.acao == Action.SEND and payroll.decision.rule == "RN01"


def test_private_evaluation_entrypoint_reports_minimized_results(snapshot, monkeypatch, tmp_path):
    from argparse import Namespace

    from evaluation import pacote2

    root = tmp_path / "origens"
    requests = root / "pedidos"
    (requests / "emails").mkdir(parents=True)
    (requests / "slack_export.json").write_text("[]")
    (requests / "pedidos.csv").write_text(
        "Id_pedido,email,data,texto\n"
        f"SYN-0,um@example.test,2026-09-14T01:00:00+00:00,Comprovante {P1}.\n"
    )
    split = tmp_path / "split"
    split.mkdir()
    (split / "split.json").write_text(
        json.dumps(
            {
                "version": 1,
                "development": [f"SYN-{i}" for i in range(120)],
                "holdout": [f"SYN-{i}" for i in range(120, 200)],
            }
        )
    )
    (split / "concluido.json").write_text('{"version":1}')
    (split / "amostra-desenvolvimento.json").write_text(
        '{"version":1,"partition":"development","rows":[{"id":"SYN-0"}]}'
    )
    gold = tmp_path / "gold.csv"
    gold.write_text(
        ",".join(pacote2.GOLD_HEADER)
        + f"\nSYN-0,enviar,{P1},misto.xml,rotulo sintetico\n"
        + "".join(f"SYN-{i},escalar,,,\n" for i in range(1, 200))
    )
    reply = json.dumps({"i": "comprovante", "m": [{"f": "protocolo", "l": P1}]})
    monkeypatch.setattr(pacote2, "OllamaBackend", lambda _: ScriptedBackend([reply]))
    result = pacote2.private_run(
        Namespace(
            root=root,
            db=snapshot.path,
            split=split,
            execution=tmp_path / "avaliar.db",
            config=tmp_path / "config.json",
            gold=gold,
            auth=None,
            phase="amostra",
            freeze=False,
            port=11437,
            model="qwen-test:local",
            digest="0" * 64,
        )
    )
    assert result["avaliacao"]["n"] == 1
    assert result["avaliacao"]["envios"]["envios_autorizacao_indeterminada"] == 1
    report = json.dumps(result)
    assert all(token not in report for token in ("SYN-0", P1, "example.test", "misto.xml"))
