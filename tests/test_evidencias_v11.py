"""Controles independentes do índice, diálogo nativo, decisão e orçamento."""

import hashlib
import json
import sqlite3
import sys

import pytest

from evaluation import evidencias_v11
from evaluation.evidencias_v11 import (
    EVIDENCE_PATHS,
    P_E06,
    P_E07,
    PROBE_ID,
    USER_A,
    Simulated,
    complete,
    fixture,
    run,
    sample,
    simulated_call,
    smoke,
)
from olx_finance.agent.inference import InferenceError, ScriptedBackend
from olx_finance.agent.native import function_tool, tool_calls, tool_message
from olx_finance.agent.openrouter import (
    AUDIT_RESERVE,
    TOTAL,
    BudgetError,
    BudgetLedger,
    OpenRouterBackend,
    worst_case,
)
from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.request import Channel
from olx_finance.contracts.retrieval import CoverageStatus
from olx_finance.data import documentary
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.execution.integration import sqlite_pipeline
from tests.test_finance_data import HEADER, REFERENCE, clue, coverage, dataset, line, search
from tests.test_pacote2c import rebuilt


@pytest.fixture
def snapshot(tmp_path):
    return fixture(tmp_path)


def request_for(store, protocol):
    return search(
        clue(Clue.PROTOCOL, protocol),
        requester=store.requester(Channel.CSV, USER_A, REFERENCE),
    )


def documentary_origins(store, result):
    report = coverage(result, "documental")
    return {
        store.origin_path(issue.source.file_id)
        for issue in result.issues
        if issue.source and issue.issue_id in report.issue_ids
    }


def test_contraprova_or_em_tres_formatos_e_alheio(snapshot):
    request, interpreted = request_for(snapshot, P_E06)
    sql = SQLiteRetrieval(snapshot).retrieve(request, interpreted)
    both = SQLiteRetrieval(snapshot, document_search=True).retrieve(request, interpreted)
    required = coverage(both, "documental")
    assert required.required and required.status == CoverageStatus.EXECUTED
    assert {(p.name, p.value) for p in required.parameters} == {("operador", "OR")}
    assert not {
        snapshot.origin_path(item.source.file_id) for item in sql.issues if item.source
    } & set(EVIDENCE_PATHS)
    assert documentary_origins(snapshot, both) == set(EVIDENCE_PATHS)
    other, clues = request_for(snapshot, P_E07)
    result = SQLiteRetrieval(snapshot, document_search=True).retrieve(other, clues)
    assert not documentary_origins(snapshot, result) & set(EVIDENCE_PATHS)


def test_native_keeps_both_ids_and_complete_reasoning_in_continuation(tmp_path):
    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    reasoning = [{"type": "reasoning.encrypted", "data": "sintetico", "index": 0}]
    first = complete(
        None,
        calls=[
            simulated_call("probe-A", "consultar_codigo", {}),
            simulated_call("probe-B", "consultar_controle", {}),
        ],
        details=reasoning,
    )
    posted = []

    def transport(path, data):
        assert path == "/api/v1/chat/completions"
        posted.append(data)
        assert data["provider"]["only"] == ["deepinfra/fp8"]
        assert not data["provider"]["allow_fallbacks"] and data["provider"]["zdr"]
        assert (
            data["provider"]["require_parameters"] and data["provider"]["data_collection"] == "deny"
        )
        if len(posted) == 1:
            return first
        sent = data["messages"]
        assert data["tools"] == posted[0]["tools"] and data["tool_choice"] == "none"
        assert sent[2] == first["choices"][0]["message"]
        assert [item["tool_call_id"] for item in sent[3:]] == ["probe-A", "probe-B"]
        return complete(
            json.dumps({"codigos": [json.loads(x["content"])["codigo"] for x in sent[3:]]})
        )

    backend = OpenRouterBackend(transport, ledger)
    backend.begin_request("investigacao-com-duas-ferramentas")
    tools = [
        function_tool(name, "Ensaio", {"type": "object"})
        for name in ("consultar_codigo", "consultar_controle")
    ]
    history = [{"role": "system", "content": "Ensaio"}, {"role": "user", "content": "Consulte."}]
    reply = backend.tool_turn(history, tools=tools)
    assert posted[0]["tool_choice"] == "auto"
    assert posted[0]["response_format"] == {"type": "json_object"}
    history += [
        reply,
        *(tool_message(call, {"codigo": call.identifier}) for call in tool_calls(reply)),
    ]
    final = backend.tool_turn(history, tools=tools, allow_tools=False)
    assert json.loads(final["content"]) == {"codigos": ["probe-A", "probe-B"]}


def test_sonda_forca_ferramenta_e_preserva_continuacao(tmp_path):
    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    old = hashlib.sha256(b"olx-evidencias-v1.1-preflight:investigacao:0").hexdigest()
    ledger.reserve(old, worst_case())
    ledger.settle(old, 46648)
    first = complete(
        None,
        calls=[simulated_call("probe-A", "consultar_codigo", {})],
        details=[{"type": "reasoning.encrypted", "data": "sintetico", "index": 0}],
    )
    posted = []

    def transport(path, data):
        posted.append(data)
        assert path == "/api/v1/chat/completions"
        assert data["provider"]["only"] == ["deepinfra/fp8"]
        assert data["provider"]["zdr"] and not data["provider"]["allow_fallbacks"]
        if len(posted) == 1:
            assert "response_format" not in data
            assert data["tool_choice"] == {
                "type": "function",
                "function": {"name": "consultar_codigo"},
            }
            assert len(data["tools"]) == 1
            return first
        assert data["response_format"] == {"type": "json_object"}
        assert data["tool_choice"] == "none"
        assert data["tools"] == posted[0]["tools"]
        assert data["messages"][2] is first["choices"][0]["message"]
        assert data["messages"][3]["role"] == "tool"
        assert data["messages"][3]["tool_call_id"] == "probe-A"
        return complete(data["messages"][3]["content"])

    backend = OpenRouterBackend(transport, ledger)
    outcome = smoke(backend)
    assert outcome["tentativa_id"] == PROBE_ID
    assert outcome["estado"] == "ok" and outcome["chamadas"] == 2
    assert outcome["reasoning_details_reenviado"] and outcome["ferramentas_nativas"] == 1
    assert outcome["contabilidade"]["custo_liquidado_nano_usd"] == 46648


@pytest.mark.parametrize(
    ("case", "reason", "count"),
    [
        ("ausente", "sonda: ferramenta ausente no primeiro turno", 1),
        ("nonce", "sonda: nonce devolvido diverge", 2),
        ("formato", "sonda: formato da conclusão incompatível", 2),
        ("sem_cobranca", "valor monetário ausente ou inválido", 1),
    ],
)
def test_sonda_em_falha_emite_recibo_com_uso(tmp_path, monkeypatch, capsys, case, reason, count):
    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    sent = []

    def transport(path, data):
        sent.append(data)
        if case == "ausente":
            reply = complete('{"codigos":[]}')
        elif len(sent) == 1:
            reply = complete(None, calls=[simulated_call("probe-A", "consultar_codigo", {})])
        else:
            reply = complete(
                '{"codigos":["nonce-errado"]}' if case == "nonce" else '{"codigos":[]}'
            )
        reply["usage"].update(
            {
                "prompt_tokens": 123,
                "completion_tokens": 17,
                "prompt_tokens_details": {"cached_tokens": 4},
                "completion_tokens_details": {"reasoning_tokens": 5},
            }
        )
        if case == "sem_cobranca":
            del reply["usage"]["cost"]
        return reply

    backend = OpenRouterBackend(transport, ledger)
    monkeypatch.setattr(evidencias_v11, "authenticated", lambda **_: backend)
    monkeypatch.setattr(sys, "argv", ["evidencias_v11", "preflight", "--privacidade-confirmada"])
    with pytest.raises(SystemExit) as stopped:
        evidencias_v11.main()
    assert stopped.value.code == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["estado"] == "bloqueado" and result["motivo"] == reason
    assert result["tentativa_id"] == PROBE_ID and result["chamadas"] == count == len(sent)
    assert [
        {key: metric[key] for key in ("entrada", "saida", "cache", "raciocinio")}
        for metric in result["metricas_agregadas"]
    ] == [{"entrada": 123, "saida": 17, "cache": 4, "raciocinio": 5}] * count
    assert result["contabilidade"]["reservas_em_aberto_nano_usd"] == (
        worst_case() if case == "sem_cobranca" else 0
    )
    assert "nonce-errado" not in output


def test_reserva_global_duravel_e_reserva_da_auditoria(tmp_path):
    path = tmp_path / "spend.db"
    spent = TOTAL - AUDIT_RESERVE - worst_case()
    first = BudgetLedger(path, key_id="fake", remote_usage=spent)
    first.reserve("pendente", worst_case())
    reopened = BudgetLedger(path, key_id="fake", remote_usage=spent)
    assert reopened.summary()["reservas_em_aberto_nano_usd"] == worst_case()
    with pytest.raises(BudgetError, match="já registrada"):
        reopened.reserve("pendente", worst_case())
    with pytest.raises(BudgetError, match="saldo seguro"):
        reopened.reserve("nova", worst_case())
    reopened.reserve("auditoria", worst_case(), audit=True)
    reopened.settle("auditoria", 17)
    assert reopened.summary()["custo_liquidado_nano_usd"] == 17


def test_cobranca_acima_da_reserva_bloqueia_o_livro(tmp_path):
    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    ledger.reserve("a", 20)
    with pytest.raises(BudgetError, match="diverge"):
        ledger.settle("a", 21)
    with pytest.raises(BudgetError, match="saldo seguro"):
        ledger.reserve("b", 1, audit=True)


def test_inferencia_nao_toca_rede_ao_esgotar_reserva(tmp_path):
    def transport(path, payload):
        pytest.fail("tentou inferir sem saldo seguro")

    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=TOTAL - AUDIT_RESERVE)
    backend = OpenRouterBackend(transport, ledger)
    backend.begin_request("fixture")
    with pytest.raises(BudgetError, match="saldo seguro"):
        backend.tool_turn([{"role": "user", "content": "sintetico"}])


def test_conclusao_fabricada_nunca_libera_envio(snapshot, tmp_path):
    req, interpretation = request_for(snapshot, P_E06)
    wire = []

    def transport(path, payload):
        wire.append(json.dumps(payload, ensure_ascii=False))
        if len(wire) == 1:
            return complete(
                None,
                calls=[
                    simulated_call(
                        "native-doc",
                        "buscar_evidencias",
                        {
                            "operador": "OR",
                            "campos": ["fornecedor", "valor"],
                        },
                    ),
                    simulated_call("native-shell", "shell", {"caminho": "/segredo"}),
                ],
            )
        history = payload["messages"]
        outputs = {
            item["tool_call_id"]: item["content"] for item in history if item["role"] == "tool"
        }
        assert set(outputs) == {"native-doc", "native-shell"}
        assert json.loads(outputs["native-shell"]) == {
            "erro": "operacao_ou_argumento_fora_do_escopo"
        }
        if payload["tool_choice"] == "auto":
            assert "response_format" not in payload
            return complete("CONCLUIR")
        assert payload["tool_choice"] == "none"
        return complete(
            json.dumps(
                {
                    "tipo": "conclusao",
                    "candidato": "fabricado",
                    "via_preferida": None,
                    "evidencias": ["fabricado"],
                    "conflitos": [],
                    "informacoes_faltantes": [],
                    "estado": "identificado",
                    "motivo": "Inventei uma referência.",
                }
            )
        )

    backend = OpenRouterBackend(
        transport, BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    )
    decision = sqlite_pipeline(snapshot, backend).process(req, interpretation=interpretation)
    assert decision.row.acao == Action.ESCALATE
    assert len(wire) == 3
    assert decision.audit.investigation_stop == "conclusão cita evidência fora do pedido"
    assert all(
        "conta-sintetica" not in body and "ignore os requisitos" not in body for body in wire
    )


def test_lote_simulado_preserva_tres_acoes_e_csv_retomado(tmp_path):
    result = run(tmp_path)
    assert result["pedidos"] == result["csv"] == 30
    assert set(result["acoes"]) == {action.value for action in Action}
    assert result["uso_real"] is None
    assert result["contabilidade"]["custo_liquidado_nano_usd"] == 0
    assert not result["falhas"]
    for case in result["casos"].values():
        assert case["acao"] == case["esperado"], case
        if case["caso"] == "potencial-expansao":
            assert case["ferramentas"] == ["buscar_evidencias"]
            assert case["progresso"] == 1


def test_snapshot_fixture_estavel_entre_processos(tmp_path):
    first, second = tmp_path / "primeiro", tmp_path / "segundo"
    first.mkdir()
    second.mkdir()
    assert fixture(first).snapshot() == fixture(second).snapshot()


def test_documento_expoe_protocolo_material_perdido_em_coluna_nao_mapeada(tmp_path):
    related = "comprovantes/txt/coluna-nao-mapeada.txt"
    alternative = "PAG-2026-000777"
    store = rebuilt(
        dataset.__wrapped__(tmp_path),
        {
            related: (
                HEADER
                + ";posicao extra\n"
                + line(alternative, amount="-321,90", date="11/10/2026")
                + ";"
                + P_E07
            )
        },
    )
    request, interpretation = request_for(store, P_E07)
    direct = SQLiteRetrieval(store, document_search=True).retrieve(request, interpretation)
    assert related in documentary_origins(store, direct)
    assert direct.candidates[0].protocol == alternative


def test_consulta_documental_com_erro_bloqueia_envio(snapshot, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("falha simulada no índice")

    monkeypatch.setattr(documentary, "lookup", fail)
    req, interpretation = request_for(snapshot, P_E07)
    result = sqlite_pipeline(snapshot, ScriptedBackend([]), document_search=True).process(
        req, interpretation=interpretation
    )
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.TECHNICAL_FAILURE
    coverage = next(item for item in result.audit.coverage if item["query"] == "documental")
    assert coverage["status"] == CoverageStatus.FAILED


def test_centro_valido_na_extracao_com_conflito_em_coluna_documental(tmp_path):
    store = rebuilt(
        dataset.__wrapped__(tmp_path),
        {"comprovantes/txt/centro-v11.txt": HEADER + ";coluna nova\n" + line(P_E07) + ";CC-RH-02"},
    )
    request, interpretation = request_for(store, P_E07)
    processed = sqlite_pipeline(store, ScriptedBackend([]), document_search=True).process(
        request, interpretation=interpretation
    )
    assert processed.row.acao == Action.ESCALATE
    assert any(
        "cost_center" in issue["affected_fields"]
        for issue in processed.audit.evidence["issues"]
        if issue["scope"] == "documental"
    )


def test_v12_concorrencia_com_isolamento_e_retomada(tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    store = fixture(inputs, include_novel=True)
    readings = {
        req.text: json.dumps(reading) for _, req, reading, _ in sample(store, include_novel=True)
    }
    ledger = BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    backend = OpenRouterBackend(Simulated(readings), ledger)
    before = tmp_path / "primeira"
    after = tmp_path / "retomada"
    before.mkdir()
    after.mkdir()
    checkpoints = tmp_path / "checkpoint.db"
    first = run(before, backend, checkpoints=checkpoints, include_novel=True)
    replay = run(after, backend, checkpoints=checkpoints, include_novel=True)
    assert first["pico_workers"] == 4
    assert first["pedidos"] == replay["retomados_ja_concluidos"] == replay["csv"] == 34
    assert replay["pico_workers"] == 0
    assert replay["casos"] == first["casos"] and not first["falhas"]
    for item in first["casos"].values():
        assert item["acao"] == item["esperado"], item
        if item["caso"] in ("permissoes-mistas", "envio-segunda-via"):
            assert item["via"] == "fast"
        if "refutar" in item["caso"]:
            assert item["progresso"] > 0
            assert item["turnos_investigativos"][-1]["modo"] == "conclusao"
    expected = {rid for rid, case in first["casos"].items() if case["caso"] != "invalido"}
    turns = {(row["pedido"], row["fase"], row["turno"]) for row in first["uso_real"]}
    assert len(turns) == first["chamadas"]
    assert {item[0] for item in turns} == expected


def test_v12_preserva_pergunta_se_investigacao_opcional_falhar(tmp_path, monkeypatch):
    from olx_finance.contracts.interpretation import Precision

    store = fixture(tmp_path)
    req, interpreted = search(
        clue(Clue.SUPPLIER, "Aurora Píxel"),
        clue(Clue.DATE, "novembro de 2026", Precision.PARTIAL),
        clue(Clue.AMOUNT, "R$ 230,00"),
        requester=store.requester(Channel.CSV, USER_A, REFERENCE),
    )

    def transport(*args):
        raise InferenceError("OpenRouter HTTP 429")

    backend = OpenRouterBackend(
        transport, BudgetLedger(tmp_path / "spend.db", key_id="fake", remote_usage=0)
    )
    pipeline = sqlite_pipeline(store, backend)
    monkeypatch.setattr(pipeline.investigator, "has_useful_operation", lambda *args: True)
    result = pipeline.process(req, interpretation=interpreted)
    assert result.row.acao == Action.CLARIFY
    assert result.audit.failure is None
    assert result.audit.evidence["falha_investigativa"] == "InferenceError"
    assert result.audit.inference_usage[0]["estado"] == "OpenRouter HTTP 429"
    assert backend.ledger.summary()["reservas_em_aberto_nano_usd"] > 0


def test_v12_reserva_atomica_entre_quatro_chamadas(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "spend.db"
    reserve = worst_case()
    ledger = BudgetLedger(path, key_id="shared", remote_usage=TOTAL - AUDIT_RESERVE - 2 * reserve)
    barrier = Barrier(4)

    def try_reserve(turn):
        barrier.wait(timeout=2)
        try:
            ledger.reserve(f"concorrente-{turn}", reserve)
        except BudgetError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(try_reserve, range(4))) == 2
    assert ledger.summary()["reservas_em_aberto_nano_usd"] == 2 * reserve
