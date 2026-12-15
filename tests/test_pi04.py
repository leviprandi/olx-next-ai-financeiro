"""Gate integrado da política de evidência observável, com fixtures sintéticas."""

import pytest

from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action, DecisionReason
from tests.test_finance_data import (
    HEADER,
    P1,
    REFERENCE,
    TAX,
    clue,
    line,
    search,
)
from tests.test_finance_data import dataset as base_dataset  # noqa: F401
from tests.test_pacote2c import decide, rebuilt

TXT = "comprovantes/txt/pi04.txt"
XML = "comprovantes/xml/pi04.xml"
SUPPLIER = clue(Clue.SUPPLIER, "Aurora Píxel")
DATE = clue(Clue.DATE, "08/09/2026")
AMOUNT = clue(Clue.AMOUNT, "640,10")
PROTOCOL = clue(Clue.PROTOCOL, P1)
ANONYMOUS = "<lote><Registro/></lote>"


@pytest.mark.parametrize("criteria", [(PROTOCOL,), (SUPPLIER, DATE, AMOUNT), (DATE, AMOUNT)])
def test_gate_t3_admite_identificacao_forte(base_dataset, criteria):  # noqa: F811
    store = rebuilt(base_dataset, {XML: ANONYMOUS})
    result = decide(store, *criteria)
    assert result.row.acao == Action.SEND
    assert result.row.Protocolo == P1
    assert result.audit.evidence["residual_ids"]
    assert not result.audit.evidence["gaps"]
    assert all("risco" not in text for text in result.row.resposta_rascunho.splitlines())


def test_gate_t3_nao_supre_pedido_insuficiente_ou_autorizacao(base_dataset):  # noqa: F811
    store = rebuilt(base_dataset, {XML: ANONYMOUS})
    assert decide(store, SUPPLIER).row.acao == Action.CLARIFY
    denied = decide(store, DATE, AMOUNT, sender="dois@example.test")
    assert denied.decision.reason == DecisionReason.ACCESS_DENIED
    assert denied.audit.evidence["residual_ids"]


@pytest.mark.parametrize("criteria", [(PROTOCOL,), (DATE, AMOUNT)])
@pytest.mark.parametrize("identifier", ["", P1 + "X", "ilegível"])
def test_gate_perder_id_preserva_vinculo_de_dois_campos(base_dataset, criteria, identifier):  # noqa: F811
    original = line(P1, amount="700,00")
    degraded = line(identifier, amount="700,00")
    assert original.split(";", 1)[1] == degraded.split(";", 1)[1]
    store = rebuilt(base_dataset, {TXT: HEADER + "\n" + degraded})
    result = decide(store, *criteria)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.evidence["gaps"]


def test_gate_coincidencias_isoladas_com_contradicao_observavel(base_dataset):  # noqa: F811
    rows = [line("", amount=str(710 + index), tax="99000000900011") for index in range(120)]
    rows += [line("", amount=str(910 + index), date="18/09/2026") for index in range(120)]
    store = rebuilt(base_dataset, {TXT: HEADER + "\n" + "\n".join(rows)})
    assert decide(store, DATE, AMOUNT).row.acao == Action.SEND


def test_gate_concorrente_incompleto_compativel_e_fragmento_aberto(base_dataset):  # noqa: F811
    compatible = line("", amount="", date="08/09/2026", tax=TAX)
    store = rebuilt(
        base_dataset,
        {TXT: HEADER + "\n" + compatible, XML: '<lote><Registro protocolo="' + P1},
    )
    result = decide(store, DATE, AMOUNT)
    assert result.row.acao != Action.SEND
    assert result.audit.evidence["gaps"]


def test_gate_investigacao_prova_alias_sem_fabricar_criterio(base_dataset):  # noqa: F811
    import json

    from olx_finance.agent.inference import ScriptedBackend
    from olx_finance.contracts.interpretation import Ambiguity
    from olx_finance.contracts.request import Channel
    from olx_finance.execution.integration import sqlite_pipeline

    store = rebuilt(base_dataset, {XML: ANONYMOUS})
    request, interpreted = search(
        SUPPLIER,
        DATE,
        AMOUNT,
        requester=store.requester(Channel.CSV, "um@example.test", REFERENCE),
    )
    interpreted = interpreted.model_copy(
        update={
            "ambiguities": (Ambiguity(field=Clue.SUPPLIER, evidence=SUPPLIER[1]),),
        }
    )
    initial = sqlite_pipeline(store, ScriptedBackend([])).process(
        request, interpretation=interpreted
    )
    assert initial.row.acao != Action.SEND
    backend = ScriptedBackend(
        [
            json.dumps(
                {
                    "tool": "resolver_fornecedor",
                    "args": {"mention": SUPPLIER[1]},
                }
            )
        ]
    )
    final = sqlite_pipeline(store, backend).process(request, interpretation=interpreted)
    assert final.audit.tool_calls == ("resolver_fornecedor",)
    assert final.row.acao == Action.SEND
    assert final.audit.evidence["residual_ids"]


@pytest.mark.parametrize("degraded", ["PAG-2026-000001X", "PAG-2026-00000"])
@pytest.mark.parametrize("criteria", [(PROTOCOL,), (DATE, AMOUNT)])
def test_rastro_danificado_so_acrescenta_hipotese(base_dataset, degraded, criteria):  # noqa: F811
    store = rebuilt(
        base_dataset,
        {
            TXT: HEADER
            + "\n"
            + line(degraded, amount="999,00", date="18/09/2026", tax="99000000900011"),
        },
    )
    result = decide(store, *criteria)
    assert result.row.acao == Action.ESCALATE
    with store.read() as db:
        assert not db.execute(
            "SELECT protocol FROM occurrences WHERE protocol=?", (degraded,)
        ).fetchall()


@pytest.mark.parametrize("when", ["20260908", "08 de setembro de 2026", "2026-09-08"])
def test_planilha_sem_cabecalho_preserva_incerteza_em_formatos_equivalentes(base_dataset, when):  # noqa: F811
    from tests.test_finance_data import workbook

    store = rebuilt(
        base_dataset,
        {
            "comprovantes/excel/pi04.xlsx": workbook(("Desconhecida", [(when, "640,10")])),
        },
    )
    assert decide(store, DATE, AMOUNT).row.acao == Action.ESCALATE


def test_metadado_com_prova_de_estrutura_e_moeda_sem_identidade(base_dataset):  # noqa: F811
    receipt = (
        f'<Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10" via="2">'
        f'<Fav cnpj="{TAX}"/><CC>CC-TI-01</CC>'
        "<Obs>PAG-2026-000999, 08/09/2026 e 99000000900011</Obs></Registro>"
    )
    another = '<Registro protocolo="PAG-2026-000999" vlr="99000000900011"/>'
    store = rebuilt(base_dataset, {XML: f"<lote>{receipt}{another}</lote>"})
    assert decide(store, PROTOCOL).row.acao == Action.SEND
    with store.read() as db:
        assert not db.execute("SELECT 1 FROM fragment_hints").fetchall()
    negative = clue(Clue.AMOUNT, "-640,10")
    positive = clue(Clue.AMOUNT, "+640,10")
    assert decide(store, PROTOCOL, negative).row.acao == Action.SEND
    assert decide(store, PROTOCOL, positive).row.acao != Action.SEND


def test_r1_nao_usa_coluna_desconhecida_com_centro_raro(base_dataset):  # noqa: F811
    from tests.test_finance_data import CENTER, workbook

    other = clue(Clue.PROTOCOL, "PAG-2026-000950")
    headers = ("Protocolo", "Fornecedor", "CNPJ", "Data", "Valor", "Via", "Descrição interna X")
    rows = [
        (
            f"PAG-2026-{950 + i:06d}",
            "Aurora Píxel",
            TAX,
            "2026-09-08",
            12,
            1,
            CENTER if not i else "n/d",
        )
        for i in range(5)
    ]
    store = rebuilt(
        base_dataset, {"comprovantes/excel/pi04.xlsx": workbook(("X", [headers, *rows]))}
    )
    assert decide(store, *[other]).row.acao != Action.SEND
    with store.read() as db:
        assert db.execute(
            "SELECT json_extract(facts,'$.cost_center.quality') FROM occurrences WHERE protocol=?",
            (other[1],),
        ).fetchone() == ("parse_failed",)


def test_esclarecimento_reduz_ambiguidade_sem_repetir_data(base_dataset):  # noqa: F811
    different = line("PAG-2026-000830", amount="642,10")
    store = rebuilt(base_dataset, {TXT: HEADER + "\n" + different})
    result = decide(store, SUPPLIER, DATE)
    assert result.row.acao == Action.CLARIFY
    question = result.row.resposta_rascunho
    assert "informar o valor" in question
    assert all(token not in question for token in ("a data", P1, "000830", TAX))
    assert decide(store, SUPPLIER, DATE, AMOUNT).row.acao == Action.SEND


def test_t3_nao_promove_valor_aproximado_a_segundo_criterio(base_dataset):  # noqa: F811
    row = line("PAG-2026-000810", amount="15000,00")
    store = rebuilt(base_dataset, {TXT: HEADER + "\n" + row, XML: ANONYMOUS})
    result = decide(store, DATE, clue(Clue.AMOUNT, "15 mil"))
    assert result.row.acao == Action.ESCALATE
    assert result.audit.evidence["gaps"]
    assert not result.audit.evidence["t3_admitidos"]


def test_perda_irreversivel_nao_certifica_historico(tmp_path):
    # O mesmo texto após a perda poderia vir de um conflito real de P1 ou
    # de uma ocorrência distinta. As duas origens não são distinguíveis no snapshot final.
    orphan = line("", amount="999,00", date="02/09/2026", tax="99000000900011")
    histories = (P1, "PAG-2026-000970")
    for index, protocol in enumerate(histories):
        folder = tmp_path / str(index)
        folder.mkdir()
        history = protocol + orphan
        assert history.split(";", 1)[1] == orphan.split(";", 1)[1]
        store = rebuilt(base_dataset.__wrapped__(folder), {TXT: HEADER + "\n" + history})
        assert decide(store, PROTOCOL).row.acao == (
            Action.ESCALATE if protocol == P1 else Action.SEND
        )
    folder = tmp_path / "perda"
    folder.mkdir()
    store = rebuilt(base_dataset.__wrapped__(folder), {TXT: HEADER + "\n" + orphan})
    result = decide(store, DATE, AMOUNT)
    assert result.row.acao == Action.SEND and result.audit.evidence["t3_admitidos"]
    assert "historico" not in result.row.resposta_rascunho


def test_data_isolada_permanece_concorrente_quando_outros_campos_sao_desconhecidos(base_dataset):  # noqa: F811
    store = rebuilt(base_dataset, {TXT: HEADER + '\n;08/09/2026;;"";;;PIX;;1'})
    result = decide(store, DATE, AMOUNT)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.evidence["gaps"]
    assert not result.audit.evidence["t3_admitidos"]


def test_t4_positivo_coluna_de_total_fora_do_registro(base_dataset):  # noqa: F811
    from tests.test_finance_data import workbook

    path = "comprovantes/excel/total.xlsx"
    data = workbook(
        (
            "Resumo",
            [
                ("Observação", "Protocolo", "Data", "Valor"),
                ("Total", None, None, 640.1),
            ],
        )
    )
    store = rebuilt(base_dataset, {path: data})
    assert decide(store, PROTOCOL).row.acao == Action.SEND
    with store.read() as db:
        assert db.execute(
            """
            SELECT relevance FROM occurrences JOIN sources USING(file_id) WHERE path=?
        """,
            (path,),
        ).fetchone() == ("nao_financeiro",)


def test_gate1_vinculo_com_folha_impede_resumo_ao_modelo(base_dataset):  # noqa: F811
    import json

    from olx_finance.agent.inference import ScriptedBackend
    from olx_finance.contracts.request import Channel
    from olx_finance.execution.integration import sqlite_pipeline

    # Rastro no campo conhecido aciona consulta de lacuna. A incerteza sobre
    # folha impede a projeção mesmo da via aparentemente permitida.
    linked = line(P1 + "X", amount="700,00", cc="CC-RH-02")
    store = rebuilt(base_dataset, {TXT: HEADER + "\n" + linked})
    request, interpretation = search(
        PROTOCOL, requester=store.requester(Channel.CSV, "um@example.test", REFERENCE)
    )
    backend = ScriptedBackend([json.dumps({"tool": "encerrar", "args": {}})])
    result = sqlite_pipeline(store, backend).process(request, interpretation=interpretation)
    assert result.row.acao == Action.ESCALATE
    assert result.audit.path == "investigation"
    _, user_prompt = backend.calls[0]
    payload = json.loads(user_prompt)
    assert payload["resumos_autorizados"] == [] and payload["inconclusivo"]
    assert "CC-RH-02" not in user_prompt and "70000" not in user_prompt
