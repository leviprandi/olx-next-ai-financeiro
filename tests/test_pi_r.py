"""Controles PI-R sobre parsers, SQLite, investigação e contrato de saída reais."""

import json
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from olx_finance.agent.inference import ScriptedBackend
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.retrieval import IssueKind
from olx_finance.data import fragments, retrieval
from olx_finance.data.store import FinancialStore
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import BatchRunner, export_csv
from olx_finance.execution.store import ConfigurationMismatch, ExecutionStore
from tests.test_finance_data import HEADER, P1, TAX_OTHER, dataset, line, v1, workbook
from tests.test_integridade_evidencias import _request
from tests.test_pacote2c import rebuilt
from tests.test_pi04 import AMOUNT, DATE, PROTOCOL, SUPPLIER

TXT = "comprovantes/txt/controle-pi-r.txt"
XML = "comprovantes/xml/controle-pi-r.xml"
XLSX = "comprovantes/excel/controle-pi-r.xlsx"
OTHER = "PAG-2026-000989"


def damaged(layout):
    raw = "PG-2026-000001"
    if layout == "txt":
        return {TXT: HEADER + "\n" + line(raw, amount="999,00", tax=TAX_OTHER)}
    if layout == "xml":
        return {XML: v1(raw, amount="999.00", tax=TAX_OTHER)}
    return {
        XLSX: workbook(
            (
                "Sintética",
                [
                    ("Protocolo", "Data", "Valor", "CNPJ", "Centro de custo", "Via"),
                    (raw, "18/09/2026", 999, TAX_OTHER, "CC-TI-01", 1),
                ],
            )
        ),
    }


@pytest.mark.parametrize("layout", ("txt", "xml", "xlsx"))
@pytest.mark.parametrize("recognize", (True, False))
def test_perda_de_rastro_nao_remove_impedimento(tmp_path, monkeypatch, layout, recognize):
    if not recognize:
        monkeypatch.setattr(fragments, "identity_traces", lambda *_args, **_kwargs: ())
    store = rebuilt(dataset.__wrapped__(tmp_path), damaged(layout))
    request, interpreted = _request(store, PROTOCOL)
    processed = sqlite_pipeline(store, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    # O caso antigo descartava uma linha sem data/valor/CNPJ em comum
    # quando a única pista lexical se perdia. O novo contrato aceita o risco
    # dessa história oculta. Com data/contexto compatível há o caso separado.
    if recognize:
        assert processed.row.acao == Action.ESCALATE and processed.audit.evidence["gaps"]
    elif layout == "xlsx":
        assert processed.row.acao == Action.SEND
    else:
        # TXT/XML da fixture ainda repetem a data do alvo, mas contradizem
        # fornecedor e valor. Não há mais vínculo observável sem o rastro.
        assert processed.row.acao == Action.SEND


def scenario(name):
    leaf = f"<protocolo>{P1}</protocolo>"
    duplicate = v1().replace(leaf, leaf * 2).replace("-640.10", "-640,10")
    if name == "delimitado":
        return {TXT: HEADER + "\n" + line(OTHER, amount="999,00", date="31/02/2026", tax=TAX_OTHER)}
    if name == "origem_vazia":
        return {TXT: HEADER + "\n" + line("", amount="999,00", date="25/09/2026")}
    if name == "muitas_indeterminadas":
        return {
            TXT: HEADER + "\n" + "\n".join(line("SEM-ID", amount=str(n)) for n in range(25, 50))
        }
    if name == "duplicata":
        return {XML: duplicate}
    if name == "duplicata_divergente":
        return {XML: duplicate.replace("-640,10", "999.00").replace("CC-TI-01", "CC-RH-02")}
    if name == "duplicata_com_perda_fonte":
        return {XML: duplicate, "comprovantes/excel/indisponivel.xlsx": b"invalido"}
    return {}


@pytest.mark.parametrize(
    ("name", "expected"),
    (
        ("integro", Action.SEND),
        ("delimitado", Action.SEND),
        ("origem_vazia", Action.SEND),
        ("muitas_indeterminadas", Action.ESCALATE),
        ("duplicata", Action.SEND),
        ("duplicata_divergente", Action.ESCALATE),
        ("duplicata_com_perda_fonte", Action.ESCALATE),
        ("pergunta_util", Action.CLARIFY),
    ),
)
def test_matriz_contextual(tmp_path, name, expected):
    root = dataset.__wrapped__(tmp_path)
    store = rebuilt(root, scenario(name))
    criteria = (DATE, AMOUNT) if name.startswith("duplicata") else (PROTOCOL,)
    request, interpreted = _request(store, *((SUPPLIER,) if name == "pergunta_util" else criteria))
    proposal = json.dumps({"tool": "consultar_lacunas", "args": {"hypothesis_ref": "g1"}})
    backend = ScriptedBackend([proposal, json.dumps({"tool": "encerrar"})])
    result = sqlite_pipeline(store, backend).process(request, interpretation=interpreted)
    assert result.row.acao == expected
    if result.row.acao == Action.SEND:
        assert result.row.Protocolo == P1
        assert result.row.Arquivo == "fixa.txt"
        assert "640,10" in result.row.resposta_rascunho
    if name.startswith("duplicata"):
        assert result.audit.tool_calls == ("consultar_lacunas",)
        assert json.loads(backend.calls[0][1])["resumos_autorizados"] == []
    if name == "duplicata_divergente":
        assert result.decision.reason == DecisionReason.CONFLICT
    if name == "pergunta_util":
        assert "data ou o valor" in result.row.resposta_rascunho
    evidence = result.audit.evidence
    with store.read() as db:
        observed = db.execute(
            "SELECT count(*) FROM occurrences o WHERE relevance!='nao_financeiro' "
            "AND EXISTS (SELECT 1 FROM issues i WHERE i.occurrence_id=o.occurrence_id)"
        ).fetchone()[0]
        if name == "delimitado":
            assert db.execute("SELECT 1 FROM occurrences WHERE protocol=?", (OTHER,)).fetchone()
    issue_counts = Counter()
    seen = set()
    for item in evidence.get("issues", ()):
        origin = item["source"] or {}
        key = (origin.get("file_id"), origin.get("position"), item["kind"])
        if key not in seen:
            issue_counts[item["kind"]] += 1
            seen.add(key)
    exclusively_blocked = (
        name == "muitas_indeterminadas"
        and not evidence.get("conflicts")
        and bool(evidence.get("gaps"))
    )
    print(
        json.dumps(
            {
                "cenario": name,
                "modo": result.audit.mode,
                "pedidos": 1,
                "acao": result.row.acao,
                "envio_esperado": int(expected == Action.SEND),
                "envio_observado": int(result.row.acao == Action.SEND),
                "envio_correto": int(result.row.acao == expected == Action.SEND),
                "excecoes_fisicas_observadas": observed,
                "recuperadas": issue_counts[IssueKind.VERIFIED_DUPLICATE],
                "pendentes": len(
                    {
                        (item["source"]["file_id"], item["source"]["position"])
                        for item in evidence.get("issues", ())
                        if item["source"] and item["issue_id"] in evidence.get("gaps", ())
                    }
                ),
                "pedido_afetado": int(bool(evidence.get("gaps") or evidence.get("conflicts"))),
                "bloqueio_exclusivo_por_excecao": int(exclusively_blocked),
                "motivo": result.decision.reason,
                "motivos_coexistentes": [
                    name
                    for name, active in (
                        ("lacuna", evidence.get("gaps")),
                        ("conflito", evidence.get("conflicts")),
                        (
                            "cobertura_incompleta",
                            any(
                                item["required"] and item["status"] in ("pendente", "falhou")
                                for item in result.audit.coverage
                            ),
                        ),
                    )
                    if active
                ],
                "investigacao_alterou_acao": int(
                    bool(evidence.get("turnos_com_progresso"))
                    and evidence.get("acao_antes_da_investigacao") != result.row.acao
                ),
            },
            ensure_ascii=False,
        )
    )


def test_folha_sem_vinculo_observavel_nao_contamina_negocio_de_outra_area(tmp_path):
    orphan = line("", date="25/09/2026", amount="999,00", cc="CC-RH-02")
    store = rebuilt(dataset.__wrapped__(tmp_path), {TXT: HEADER + "\n" + orphan})
    request, interpreted = _request(store, PROTOCOL)
    result = sqlite_pipeline(store, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    assert result.row.acao == Action.SEND and not result.audit.evidence["gaps"]


def test_erro_na_consulta_obrigatoria_escala(tmp_path, monkeypatch):
    store = rebuilt(dataset.__wrapped__(tmp_path), {})
    request, interpreted = _request(store, PROTOCOL)

    def failed_observation(_db, _criteria, _ids):
        raise sqlite3.OperationalError("inventario indisponivel")

    monkeypatch.setattr(retrieval, "observable_defects", failed_observation)
    result = sqlite_pipeline(store, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    assert result.decision.reason == DecisionReason.TECHNICAL_FAILURE
    assert any(
        item["query"] == "lacunas" and item["status"] == "falhou" for item in result.audit.coverage
    )


def test_retomada_contextual_recusa_perfis_anteriores(tmp_path, monkeypatch):
    store = rebuilt(dataset.__wrapped__(tmp_path), {})
    request, interpreted = _request(store, PROTOCOL)
    pipeline = sqlite_pipeline(store, ScriptedBackend([]))
    config = {"modo_operacional": "contextual", "snapshot": store.snapshot()}
    checkpoint = tmp_path / "execucao.db"
    with closing(ExecutionStore(checkpoint, config)) as run:
        run.enqueue([request.request_id])
        run.checkpoint(request.request_id, "interpretacao", interpreted.model_dump_json())
        assert BatchRunner(run, pipeline, lambda _: request).run() == {"concluido": 1}
        assert run.results()[0].acao == Action.SEND
    for retired in ("principal", "contingencia", "triagem"):
        with pytest.raises(ValueError, match="modo_nao_disponivel"):
            ExecutionStore(checkpoint, config | {"modo_operacional": retired})
        with monkeypatch.context() as patch:
            patch.setenv("OLX_MODO_OPERACIONAL", retired)
            with pytest.raises(ValueError, match="modo_nao_disponivel"):
                sqlite_pipeline(store, ScriptedBackend([]))
    with pytest.raises(ConfigurationMismatch, match="revisao_politica"):
        ExecutionStore(checkpoint, config | {"revisao_politica": "PI-R-1.1"})
    with closing(ExecutionStore(checkpoint, config)) as run:
        assert BatchRunner(run, pipeline, lambda _: request).run() == {"concluido": 1}
        assert export_csv(run, {request.request_id}, tmp_path / "resultado.csv") == 1


def test_snapshot_sem_revisao_de_qualidade_e_recusado(tmp_path):
    store = rebuilt(dataset.__wrapped__(tmp_path), {})
    clone = tmp_path / "anterior.db"
    with store.read() as db, closing(sqlite3.connect(clone)) as target:
        db.backup(target)
        target.execute("DELETE FROM metadata WHERE key='exception_inventory'")
        target.commit()
    with pytest.raises(ValueError, match="versao_financeira_incompativel"):
        FinancialStore(clone).snapshot()
