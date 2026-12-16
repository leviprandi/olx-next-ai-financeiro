"""Integração da decisão contextual com as fontes e seus defeitos observáveis."""

import json
from contextlib import closing

import pytest

from olx_finance.agent.inference import ScriptedBackend
from olx_finance.contracts.interpretation import Clue, Precision
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.request import Channel
from olx_finance.data import fragments
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import export_csv
from olx_finance.execution.store import ConfigurationMismatch, ExecutionStore, StoredResult
from olx_finance.output.templates import OutputViolation
from tests.test_finance_data import (
    CENTER,
    HEADER,
    P1,
    REFERENCE,
    TAX,
    TAX_OTHER,
    clue,
    dataset,
    line,
    search,
    v1,
    workbook,
)
from tests.test_pacote2c import rebuilt
from tests.test_pi04 import AMOUNT, DATE, PROTOCOL, SUPPLIER

TXT = "comprovantes/txt/contextual.txt"
XML = "comprovantes/xml/contextual.xml"
XLSX = "comprovantes/excel/contextual.xlsx"
P4 = "PAG-2026-000504"
P5 = "PAG-2026-000505"
P7 = "PAG-2026-000507"
P8 = "PAG-2026-000508"
DUPLICATE = "comprovantes/xml/duplicata-contextual.xml"
CONFLICT = "comprovantes/xml/conflito-contextual.xml"
ORPHANS = "comprovantes/txt/anonimos-contextual.txt"
LEAKS = ("CC-RH-02", "conta-sintetica", TAX, TAX_OTHER, "20/11/2026", "2026-11-20")


def unmatched(layout, *, protocol="", center=CENTER, related=False, same_supplier=False):
    day = "08/09/2026" if related else "25/09/2026" if same_supplier else "25/01/2025"
    amount = "640,10" if related else "999,00" if same_supplier else "1,00"
    tax = TAX if same_supplier or related else TAX_OTHER
    name = "Aurora Píxel" if tax == TAX else "Bosque Lunar"
    if layout == "txt":
        return {
            TXT: HEADER
            + "\n"
            + line(protocol, date=day, amount=amount, cc=center, tax=tax, name=name)
        }
    if layout == "xml":
        iso_day = "-".join(reversed(day.split("/")))
        body = v1(protocol, amount=amount, tax=tax, name=name, center=center)
        return {XML: body.replace("2026-09-08", iso_day)}
    return {
        XLSX: workbook(
            (
                "Sintética",
                [
                    ("Protocolo", "Data", "Valor", "CNPJ", "Centro de custo", "Via"),
                    (protocol, day, amount, tax, center, 1),
                ],
            )
        )
    }


def repeated_protocol(receipt, protocol):
    leaf = f"<protocolo>{protocol}</protocolo>"
    return receipt.replace(leaf, leaf * 2)


def contextual_files(*, investigation=False):
    """Candidatos mistos e defeitos presentes no mesmo snapshot sintético."""
    entries = [
        line(P4, amount="230,00", date="13/11/2026"),
        line(P5, amount="230,00", date="16/11/2026", cc="CC-RH-02"),
        line(P7, amount="899,00", date="04/10/2026", cc=""),
        line(P8, amount="880,00", date="20/11/2026"),
    ]
    files = {"comprovantes/txt/pedidos-contextuais.txt": HEADER + "\n" + "\n".join(entries)}
    if investigation:
        files[DUPLICATE] = repeated_protocol(v1(amount="-640,10"), P1)
        files[CONFLICT] = repeated_protocol(
            v1(P8, amount="770,00", center="CC-RH-02").replace("2026-09-08", "2026-11-20"), P8
        )
        files[ORPHANS] = (
            HEADER
            + "\n"
            + "\n".join(
                (
                    line("", date="25/01/2025", amount="1,00", tax=TAX_OTHER, name="Bosque Lunar"),
                    line("ID INVÁLIDO", date="02/03/2025", amount="17,30", cc="CC-INVALIDO"),
                )
            )
        )
    return files


def process_request(store, *hints, sender="um@example.test", replies=()):
    request, parsed = search(*hints, requester=store.requester(Channel.CSV, sender, REFERENCE))
    backend = ScriptedBackend(list(replies))
    result = sqlite_pipeline(store, backend).process(request, interpretation=parsed)
    return result, backend


def test_via_anterior_vazia_nao_mascara_contradicao_da_segunda_via(tmp_path):
    rows = (
        line(P4, date="20/11/2026", amount="375,00"),
        line(P5, date="20/11/2026", amount=""),
        line(P5, date="20/11/2026", amount="-375,00").removesuffix("1") + "2",
    )
    store = rebuilt(dataset.__wrapped__(tmp_path), {TXT: "\n".join((HEADER, *rows))})
    result, _ = process_request(store, clue(Clue.DATE, "20/11/2026"), clue(Clue.AMOUNT, "+375,00"))
    assert result.row.acao == Action.SEND and result.decision.references.protocols == (P4,)


def test_mes_numerico_atende_pagamentos_nos_dois_limites_do_intervalo(tmp_path):
    rows = (
        line(P4, date="01/02/2024", amount="375,00"),
        line(P5, date="31/01/2024", amount="375,00"),
        line(P7, date="29/02/2024", amount="390,00"),
        line(P8, date="01/03/2024", amount="390,00"),
    )
    store = rebuilt(dataset.__wrapped__(tmp_path), {TXT: "\n".join((HEADER, *rows))})
    for amount, expected in (("375,00", P4), ("390,00", P7)):
        result, _ = process_request(store, clue(Clue.DATE, "02/2024"), clue(Clue.AMOUNT, amount))
        assert result.row.acao == Action.SEND and result.decision.references.protocols == (
            expected,
        )


@pytest.mark.parametrize("layout", ("txt", "xml", "xlsx"))
def test_a01_registro_sem_relacao_preserva_as_decisoes(tmp_path, layout):
    baseline = rebuilt(dataset.__wrapped__(tmp_path / "controle"), contextual_files())
    files = contextual_files() | unmatched(layout)
    observed = rebuilt(dataset.__wrapped__(tmp_path / "com_orfao"), files)
    cases = [
        ((PROTOCOL,), "um@example.test", (Action.SEND, DecisionReason.AUTHORIZED)),
        ((DATE, AMOUNT), "um@example.test", (Action.SEND, DecisionReason.AUTHORIZED)),
        ((PROTOCOL,), "dois@example.test", (Action.ESCALATE, DecisionReason.ACCESS_DENIED)),
        (
            (clue(Clue.PROTOCOL, "PAG-2026-000999"),),
            "um@example.test",
            (Action.ESCALATE, DecisionReason.NO_MATCH),
        ),
        (
            (
                SUPPLIER,
                clue(Clue.DATE, "novembro de 2026", Precision.APPROXIMATE),
                clue(Clue.AMOUNT, "230,00"),
            ),
            "um@example.test",
            (Action.CLARIFY, DecisionReason.AMBIGUITY),
        ),
        ((SUPPLIER,), "um@example.test", (Action.CLARIFY, DecisionReason.CLARIFICATION)),
    ]
    for hints, sender, expected in cases:
        before, _ = process_request(baseline, *hints, sender=sender)
        after, backend = process_request(observed, *hints, sender=sender)
        assert (after.row.acao, after.decision.reason) == expected
        assert before.row == after.row
        if expected[1] == DecisionReason.AMBIGUITY:
            assert "a data exata" in after.row.resposta_rascunho
            assert P4 not in after.row.resposta_rascunho and P5 not in after.row.resposta_rascunho
            assert P4 in after.row.Protocolo and P5 in after.row.Protocolo
            assert all(not json.loads(user)["resumos_autorizados"] for _, user in backend.calls)


@pytest.mark.parametrize("layout", ("txt", "xml"))
@pytest.mark.parametrize("center", (CENTER, "", "CC-ZZ-99", "C�-T�", "CC-RH-02"))
@pytest.mark.parametrize("hints", ((PROTOCOL,), (DATE, AMOUNT)))
@pytest.mark.parametrize("linked", (False, True))
def test_pi_r03_centro_nao_altera_vinculo_observavel(tmp_path, layout, center, hints, linked):
    # O par original tem fornecedor igual, data e valor verificados divergentes.
    # O par vinculado fixa fornecedor e data/valor compatíveis e varia só o centro.
    facts = unmatched(layout, center=center, related=linked, same_supplier=True)
    store = rebuilt(dataset.__wrapped__(tmp_path), facts)
    result, _ = process_request(store, *hints)
    if linked:
        assert result.row.acao == Action.ESCALATE
        assert result.decision.reason == DecisionReason.QUALITY
        assert result.audit.evidence["gaps"]
        assert not result.row.Arquivo
    else:
        assert result.row.acao == Action.SEND and result.row.Protocolo == P1
        assert not result.audit.evidence["gaps"]


@pytest.mark.parametrize(
    "layout,identifier,counterpart",
    [
        ("txt", "AG-2026-00000", "PAG-2026-00000"),
        ("txt", "G-2026-00000", "PAG-2026-00000"),
        ("txt", "AG-2026-000001.", P1 + "."),
        ("txt", "AG-2026-000001X", P1 + "X"),
        ("txt", "ref AG-2026-000001", "ref " + P1),
        ("txt", "AG-2026-000001 (dup)", P1 + " (dup)"),
        pytest.param("txt", P1.replace("-", "\u200b"), None, id="D2-zwsp-200b"),
        pytest.param("txt", P1.replace("-", "\u00ad"), None, id="D2-hifen-suave-00ad"),
        ("txt", "PA-2026-000001", "2026-000001"),
        ("txt", "P-2026-000001", "2026-000001"),
        ("txt", "PG-2026-000001", "2026-000001"),
        ("xlsx", "AG-2026-000001X", None),
        ("xml", "AG-2026-000001X", None),
        ("xlsx", "ref AG-2026-000001", None),
        ("xml", "ref AG-2026-000001", None),
    ],
)
def test_regressao_protocolo_preserva_indicio(tmp_path, layout, identifier, counterpart):
    for idx, value in enumerate(filter(None, (identifier, counterpart))):
        store = rebuilt(dataset.__wrapped__(tmp_path / str(idx)), unmatched(layout, protocol=value))
        result, _ = process_request(store, PROTOCOL)
        assert (
            result.row.acao == Action.ESCALATE and result.decision.reason == DecisionReason.QUALITY
        )
        assert result.audit.evidence["gaps"] and not result.row.Arquivo


@pytest.mark.parametrize("layout", ("txt", "xml", "xlsx"))
def test_perda_do_rastro_nao_exclui_ocorrencia_ja_plausivel(tmp_path, layout, monkeypatch):
    monkeypatch.setattr(fragments, "identity_traces", lambda *_args, **_kwargs: ())
    store = rebuilt(
        dataset.__wrapped__(tmp_path), unmatched(layout, protocol="PG-2026-000001", related=True)
    )
    result, _ = process_request(store, PROTOCOL)
    assert result.decision.reason == DecisionReason.QUALITY
    assert result.audit.evidence["gaps"] and not result.row.Arquivo


def test_exportacao_rejeita_rascunho_persistido_com_dado_bancario(tmp_path):
    destination = tmp_path / "resultado.csv"
    with closing(ExecutionStore(tmp_path / "execucao.db", {})) as run:
        run.enqueue(["sintetico"])
        run.complete(
            StoredResult(
                "sintetico", Action.ESCALATE, "", "", "MOTIVO", "Financeiro. Conta 123456789."
            ),
            {},
        )
        with pytest.raises(OutputViolation, match="dado bancário"):
            export_csv(run, {"sintetico"}, destination)
    assert not destination.exists()
    with pytest.raises(ConfigurationMismatch, match="revisao_politica_incompativel"):
        ExecutionStore(tmp_path / "antigo.db", {"revisao_politica": "PI-R"})


def test_centro_informado_nao_elimina_pagamento_plausivel_de_outra_area(tmp_path):
    store = rebuilt(dataset.__wrapped__(tmp_path), contextual_files())
    result, backend = process_request(
        store,
        SUPPLIER,
        clue(Clue.DATE, "novembro de 2026", Precision.APPROXIMATE),
        clue(Clue.AMOUNT, "230,00"),
        clue(Clue.COST_CENTER, CENTER),
    )
    assert result.row.acao == Action.CLARIFY and result.decision.reason == DecisionReason.AMBIGUITY
    assert len(result.audit.evidence["plausible"]) == 2
    assert all(not json.loads(user)["resumos_autorizados"] for _, user in backend.calls)


def test_fonte_financeira_indisponivel_compromete_envio_e_ausencia(tmp_path):
    store = rebuilt(
        dataset.__wrapped__(tmp_path), {"comprovantes/excel/fonte-indisponivel.xlsx": b"truncado"}
    )
    for hint in (PROTOCOL, clue(Clue.PROTOCOL, "PAG-2026-000999")):
        result, _ = process_request(store, hint)
        assert result.decision.reason == DecisionReason.QUALITY
        assert result.audit.evidence["gaps"]
        assert any(
            issue["kind"] == "fonte_indisponivel" for issue in result.audit.evidence["issues"]
        )
        assert not result.row.Arquivo
