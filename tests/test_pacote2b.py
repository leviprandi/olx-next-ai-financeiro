import csv
import json
import sqlite3
from argparse import Namespace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from evaluation.pacote2 import (
    AUTH_HEADER,
    OFFICIAL_GOLD_HEADER,
    evaluate_results,
    load_requests,
    parse_authorizations,
    preflight,
    read_gold,
    reconcile_ids,
    scan_requests,
)
from evaluation.pacote2_synthetic import synthetic_store
from olx_finance.agent.temporal import resolve_date
from olx_finance.contracts.policy import Action
from olx_finance.contracts.request import IdentityStatus
from olx_finance.data.query import date_range
from olx_finance.data.requests import csv_requests, eml_request, reference, slack_requests
from olx_finance.execution.integration import load_readonly_snapshot, validate_snapshot
from olx_finance.execution.store import StoredResult


@pytest.fixture
def snapshot(tmp_path):
    return synthetic_store(tmp_path)


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("", "referencia_ausente"),
        ("2026-02-30 01:00", "referencia_invalida"),
        ("2026-01-01", "referencia_invalida"),
        ("2018-02-17 23:30:00", "horario_local_ambiguo"),
        ("2018-11-04 00:30:00", "horario_local_inexistente"),
    ],
)
def test_invalid_and_ambiguous_wall_clock(value, code):
    with pytest.raises(ValueError, match=code):
        reference(value)


def test_csv_timezone_provenance_and_calendar_boundaries(snapshot):
    provenance = {}
    parsed = tuple(
        csv_requests(
            b"id_pedido,data_hora,solicitante,email,area,texto\n"
            b"0001,2027-01-01T01:00:00Z,Nome,um@example.test,Financeiro,Ontem\n"
            b"0002,2027-01-01 01:00:00,Nome,um@example.test,RH,Ontem\n",
            snapshot,
            observe=provenance.__setitem__,
        )
    )
    assert [item.request_id for item in parsed] == ["0001", "0002"]
    assert provenance["0001"].original.endswith("Z")
    assert provenance["0002"].convention == "csv_sao_paulo_premissa"
    assert parsed[1].requester.department_id == "tecnologia"
    utc_row = parsed[0].requester.reference_at
    assert utc_row.isoformat() == "2026-12-31T22:00:00-03:00"
    assert utc_row.astimezone(UTC) == datetime(2027, 1, 1, 1, tzinfo=UTC)
    assert resolve_date("ontem", utc_row).start == date(2026, 12, 30)
    monday_week = resolve_date("semana passada", parsed[1].requester.reference_at)
    assert (monday_week.start, monday_week.end) == (date(2026, 12, 21), date(2026, 12, 27))
    assert resolve_date("mês passado", parsed[1].requester.reference_at).start == date(2026, 12, 1)
    assert date_range("31/12", date(2027, 1, 1)).lower == date(2026, 12, 31)


def test_slack_documented_ids_and_epoc_precision(snapshot):
    payload = b"""{"channel":"sintetico","messages":[
       {"pedido_id":"001","ts":1798765200,"user":"U123","user_name":"RH","text":"teste"},
       {"pedido_id":"002","ts":1798765200.123456,"user":"U456","text":"teste"},
       {"pedido_id":"003","id_pedido":"divergente","ts":1798765200,"user":"U123","text":"teste"},
       {"ts":"1798765200.900000","user":"U123","text":"teste"}]}"""
    issues = []
    first, second = slack_requests(payload, snapshot, on_issue=issues.append)
    assert first.request_id == "001" and first.requester.sender_id == "U123"
    assert first.requester.reference_at.isoformat() == "2026-12-31T22:00:00-03:00"
    assert second.requester.reference_at.microsecond == 123456
    assert second.requester.identity_status == IdentityStatus.CONFLICTING
    assert issues == ["identificador_slack_ambiguo", "identificador_slack_ausente"]


def test_eml_message_id_from_and_unknown_offset(snapshot):
    message = (
        b"Message-ID: <m-001@example.test>\r\nFrom: U <um@example.test>\r\n"
        b"Date: Fri, 1 Jan 2027 01:00:00 +0000\r\nSubject: Comprovante\r\n\r\nCorpo."
    )
    evidence = {}
    matched = eml_request(message, "m-001.eml", snapshot, observe=evidence.__setitem__)
    assert matched.request_id == "m-001"
    assert matched.requester.requester_id == "req-1"
    assert matched.requester.reference_at.date() == date(2026, 12, 31)
    assert evidence["m-001"].original.endswith("+0000")
    with pytest.raises(ValueError, match="sem_correspondencia"):
        eml_request(message, "outro.eml", snapshot)
    with pytest.raises(ValueError, match="offset_desconhecido"):
        eml_request(message.replace(b"+0000", b"-0000"), "m-001.eml", snapshot)
    conflicted = eml_request(
        message.replace(b"Date:", b"From: R <dois@example.test>\r\nDate:"),
        "m-001.eml",
        snapshot,
    )
    assert conflicted.requester.identity_status == IdentityStatus.CONFLICTING
    assert conflicted.requester.department_id is None


def test_eml_message_id_casefold_preserves_canonical_id_and_strict_reconciliation(snapshot):
    message = (
        b"Message-ID: <ped-001@example.test>\r\nFrom: U <um@example.test>\r\n"
        b"Date: Fri, 1 Jan 2027 01:00:00 +0000\r\n\r\nCorpo."
    )
    evidence = {}
    request = eml_request(message, "PED-001.eml", snapshot, observe=evidence.__setitem__)
    assert request.request_id == "PED-001"
    assert request.requester.requester_id == "req-1"
    assert set(evidence) == {"PED-001"}
    assert reconcile_ids({"PED-001": request}, {"PED-001": None})["rotulados_ausentes"] == 0
    assert reconcile_ids({"PED-001": request}, {"ped-001": None})["rotulados_ausentes"] == 1
    with pytest.raises(ValueError, match="sem_correspondencia"):
        eml_request(b"X-Id-Pedido: ped-001\r\n" + message, "PED-001.eml", snapshot)


def test_eml_casefold_collision_blocks_both_members(snapshot, tmp_path, monkeypatch):
    root = tmp_path / "origens"
    orders = root / "pedidos"
    emls = orders / "emails"
    emls.mkdir(parents=True)
    (orders / "pedidos.csv").write_text("id_pedido,data_hora,email,texto\n")
    (orders / "slack_export.json").write_text('{"channel":"sintetico","messages":[]}')
    message = (
        b"Message-ID: <ped-001@example.test>\r\nFrom: U <um@example.test>\r\n"
        b"Date: Fri, 1 Jan 2027 01:00:00 +0000\r\n\r\nCorpo."
    )
    # Represente membros de uma origem sensível a caixa mesmo em volumes macOS comuns.
    alternate = emls / "outra_pasta"
    alternate.mkdir()
    first, second = emls / "PED-001.eml", alternate / "ped-001.eml"
    first.write_bytes(message)
    second.write_bytes(message)
    glob = Path.glob

    def members(path, pattern):
        return iter((first, second)) if path == emls and pattern == "*.eml" else glob(path, pattern)

    monkeypatch.setattr(Path, "glob", members)
    requests, evidence, report = scan_requests(root, snapshot)
    assert requests == evidence == {}
    assert report["validos_por_canal"] == {}
    assert report["falhas_individuais"] == {"eml/identificador_eml_colisao_de_caixa": 2}
    assert report["falhas_sistemicas"] == {}
    with pytest.raises(ValueError, match="pedidos_incompativeis_consulte_preflight"):
        load_requests(root, snapshot)


def test_training_contract_and_exact_official_complement(tmp_path):
    gold = tmp_path / "gold.csv"
    gold.write_text(
        ",".join(OFFICIAL_GOLD_HEADER)
        + "\n0000,pedir_informacao,P1 | P2,,motivo original\n"
        + "".join(f"{i:04d},escalar,,,\n" for i in range(1, 200))
    )
    parsed = read_gold(gold)
    assert parsed["0000"] == (Action.CLARIFY, "P1 | P2", "", "motivo original")
    assert parsed["0001"] == (Action.ESCALATE, "", "", "")
    report = reconcile_ids(dict.fromkeys(f"{i:04d}" for i in range(8000)), parsed)
    assert report == {
        "rotulados_localizados": 200,
        "rotulados_ausentes": 0,
        "complemento_oficial": 7800,
    }
    gold.write_text(gold.read_text().replace("0001,", "0000,"))
    with pytest.raises(ValueError, match="id_gabarito"):
        read_gold(gold)


def test_read_only_snapshot_reuse_and_rejection(snapshot, tmp_path):
    root = tmp_path / "origens"
    before = snapshot.path.read_bytes()
    report = validate_snapshot(load_readonly_snapshot(snapshot.path), root)
    assert report["snapshot_sha256"] == snapshot.snapshot().removeprefix("snap-")
    assert snapshot.path.read_bytes() == before
    journal = snapshot.path.with_name(snapshot.path.name + "-wal")
    journal.touch()
    with pytest.raises(ValueError, match="journal"):
        load_readonly_snapshot(snapshot.path)
    journal.unlink()
    target = root / "comprovantes/xml/misto.xml"
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="origens_divergentes"):
        validate_snapshot(load_readonly_snapshot(snapshot.path), root)


def test_preflight_collects_multiple_failures_without_exposing_inputs(snapshot, tmp_path):
    root = tmp_path / "origens"
    orders = root / "pedidos"
    (orders / "emails").mkdir(parents=True)
    (orders / "pedidos.csv").write_text(
        "id_pedido,data_hora,email,texto\n"
        "ID-RESTRITO,2018-11-04 00:30:00,um@example.test,CONTEUDO-RESTRITO\n"
        "ID-RESTRITO-2,INVALIDA,um@example.test,CONTEUDO-RESTRITO\n"
    )
    (orders / "slack_export.json").write_text('{"channel":"restrito","messages":[{}]}')
    (orders / "emails" / "CONTEUDO-RESTRITO.eml").write_text("From: um@example.test\n\nRestrito")
    gold = tmp_path / "gold.csv"
    gold.write_text("CONTEUDO-RESTRITO\n")
    checkpoint = tmp_path / "old.db"
    with sqlite3.connect(checkpoint) as db:
        db.execute("CREATE TABLE run_meta(key,value)")
        db.execute("INSERT INTO run_meta VALUES ('config_json','{}')")
    report = preflight(
        Namespace(
            root=root,
            db=snapshot.path,
            split=None,
            gold=gold,
            encodings=None,
            auth=None,
            checkpoint=[checkpoint],
        )
    )
    assert report["snapshot"]["integridade"] == "verificada"
    assert set(report["bloqueios"]) == {"pedidos", "contagem_por_canal", "gabarito", "checkpoints"}
    assert report["pedidos"]["falhas_individuais"] == {
        "csv/horario_local_inexistente": 1,
        "csv/referencia_invalida": 1,
        "slack/mensagem_slack": 1,
        "eml/referencia_ausente": 1,
    }
    sanitized = json.dumps(report)
    assert all(key not in sanitized for key in ("RESTRITO", "example.test", "00:30:00"))


def test_authorization_denominators_and_undetermined(tmp_path):
    auth_path = tmp_path / "review.csv"
    with auth_path.open("w") as handle:
        writer = csv.writer(handle)
        writer.writerow(AUTH_HEADER)
        writer.writerow(("one", "P1", "permitida"))
        writer.writerow(("two", "P2", "negada"))
    records = [
        StoredResult(key, Action.SEND.value, protocol, "source", "", "")
        for key, protocol in (("one", "P1"), ("two", "P2"), ("three", "P3"))
    ]
    results = evaluate_results(
        records,
        {
            "one": (Action.SEND, "P1", "source"),
            "two": (Action.ESCALATE, "", ""),
            "three": (Action.SEND, "P3", "other"),
        },
        parse_authorizations(auth_path, {"one", "two", "three"}),
    )["envios"]
    assert results["envios"] == 3
    assert results["envios_autorizacao_permitida"] == 1
    assert results["envios_autorizacao_negada"] == 1
    assert results["envios_autorizacao_indeterminada"] == 1
    assert results["envios_autorizacao_nao_verificada"] == 1
    assert results["envios_corretos_e_autorizados_independentemente"] == 1


def test_preflight_prepares_and_preserves_reviewed_group_partition(snapshot, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from evaluation import pacote2

    requests = {f"P{i:04d}": SimpleNamespace(text=f"Sintético {i // 2}") for i in range(8000)}
    monkeypatch.setattr(
        pacote2,
        "scan_requests",
        lambda *_: (
            requests,
            {},
            {
                "validos_por_canal": {"csv": 3000, "slack": 3000, "eml": 2000},
                "identidades": {
                    "csv/resolvida": 3000,
                    "slack/resolvida": 3000,
                    "eml/resolvida": 2000,
                },
                "referencias_temporais": {},
                "falhas_individuais": {},
                "falhas_sistemicas": {},
            },
        ),
    )
    gold = tmp_path / "gold.csv"
    groups = tmp_path / "groups.csv"
    actions = tuple(Action)
    gold.write_text(
        ",".join(OFFICIAL_GOLD_HEADER)
        + "\n"
        + "".join(f"P{i:04d},{actions[i // 2 % 3].value},,,\n" for i in range(200))
    )
    groups.write_text("Id_pedido,grupo\n" + "".join(f"P{i:04d},G{i // 2}\n" for i in range(200)))
    args = Namespace(
        root=tmp_path / "origens",
        db=snapshot.path,
        split=tmp_path / "split",
        gold=gold,
        encodings=None,
        auth=None,
        checkpoint=[],
        groups=groups,
        labels=tmp_path / "labels.csv",
    )
    before = preflight(args)
    assert before["estado"] == "estrutura_validada"
    assert before["particao"]["estado"] == "pronta_para_congelar"
    assert before["conjuntos"]["complemento_oficial"] == 7800
    assert pacote2.prepare_partition(args)["split"] == "congelado"
    recorded = (args.split / "split.json").read_bytes()
    preserved = preflight(args)
    assert preserved["particao"]["estado"] == "preservar"
    assert pacote2.prepare_partition(args)["particao"] == "preservada"
    assert (args.split / "split.json").read_bytes() == recorded
    # 2C (IMP-06): primeira execução, com partição congelada, snapshot anterior existente e
    # novo snapshot ainda ausente. A verificação não abre o novo snapshot e nada se altera.
    import hashlib

    old_hash = hashlib.sha256(snapshot.path.read_bytes()).hexdigest()
    new_path = tmp_path / "financeiro-p2c.db"
    args.db = new_path
    assert not new_path.exists()
    verified = pacote2.prepare_partition(args)
    assert verified == {"particao": "preservada", "verificacao": "independente_do_snapshot"}
    assert not new_path.exists()
    assert (args.split / "split.json").read_bytes() == recorded
    assert hashlib.sha256(snapshot.path.read_bytes()).hexdigest() == old_hash
    from olx_finance.data.store import FinancialStore, build

    build(tmp_path / "origens", new_path)
    assert FinancialStore(new_path).snapshot().startswith("snap-")
    assert hashlib.sha256(snapshot.path.read_bytes()).hexdigest() == old_hash
    assert pacote2.prepare_partition(args)["particao"] == "preservada"
