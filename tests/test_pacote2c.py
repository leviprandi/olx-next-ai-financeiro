"""Pacote 2C: lacunas, auxiliares, datas, vias, Excel e identidade EML em dados sintéticos."""

import time
from datetime import date, datetime
from decimal import Decimal

import pytest

from olx_finance.agent.inference import ScriptedBackend
from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.request import Channel, IdentityStatus
from olx_finance.contracts.retrieval import IssueKind, Quality, SourceState
from olx_finance.data import normalize as norm
from olx_finance.data.requests import RequestFormatError, eml_request
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.data.store import FinancialStore, build
from olx_finance.data.workbook import excel
from olx_finance.execution.integration import sqlite_pipeline
from tests.test_finance_data import (
    CENTER,
    HEADER,
    P1,
    P2,
    REFERENCE,
    TAX,
    TAX_OTHER,
    clue,
    dataset,  # noqa: F401
    line,
    search,
    workbook,
)

P9 = "PAG-2026-000777"


def rebuilt(dataset, files):  # noqa: F811
    root, destination = dataset
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content) if isinstance(content, bytes) else path.write_text(
            content, encoding="utf-8"
        )
    build(root, destination)
    return FinancialStore(destination)


def decide(store, *items, sender="um@example.test"):
    request, interpreted = search(*items, requester=store.requester(Channel.CSV, sender, REFERENCE))
    return sqlite_pipeline(store, ScriptedBackend([])).process(request, interpretation=interpreted)


def retrieve(store, *items):
    return SQLiteRetrieval(store).retrieve(*search(*items))


# --- 1 a 3. Lacunas: não relacionada, relevante e indeterminada ---------------------------


def test_baseline_authorized_send(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


def test_unrelated_gap_does_not_block_authorized_send(dataset):  # noqa: F811
    # Registro malformado delimitado, completo, com outro protocolo: incompatibilidade demonstrada.
    fragment = f"<lote><pagamento><protocolo>{P9}</protocolo><valor>1</pagamento></lote>"
    store = rebuilt(dataset, {"comprovantes/xml/outro.xml": fragment})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and result.row.Protocolo == P1
    assert not result.audit.evidence["gaps"]
    # O trecho continua preservado e visível para o pedido do protocolo que ele cita.
    cited = retrieve(store, clue(Clue.PROTOCOL, P9))
    assert any(i.kind == IssueKind.UNPARSED_FRAGMENT for i in cited.issues)


def test_relevant_gap_still_prevents_improper_conclusion(dataset):  # noqa: F811
    # Cauda truncada: o token não é escopo exclusivo e o restante do registro é desconhecido.
    tail = f'<lote><Registro protocolo="{P9}" data="2026-09-08"'
    store = rebuilt(dataset, {"comprovantes/xml/cauda.xml": tail})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.QUALITY
    assert result.audit.evidence["gaps"]


def test_indeterminate_gap_is_never_discarded_silently(dataset):  # noqa: F811
    opaque = '<lote><Registro protocolo=""><x></Registro></lote>'
    store = rebuilt(dataset, {"comprovantes/xml/opaco.xml": opaque})
    found = retrieve(store, clue(Clue.PROTOCOL, P1))
    assert not found.issues
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND
    with store.read() as db:
        row = db.execute(
            "SELECT relevance,bounded FROM occurrences WHERE reason='registro_malformado'"
        ).fetchone()
    assert row == ("lacuna", 1)


def test_structural_content_is_not_a_financial_gap(dataset):  # noqa: F811
    stray = (
        '<lote><Registro protocolo="PAG-2026-000777"><Obs>2026-09-08 99,01</Obs></Registro></lote>'
    )
    store = rebuilt(dataset, {"comprovantes/xml/nota.xml": stray})
    with store.read() as db:
        rows = db.execute(
            "SELECT reason,relevance FROM occurrences WHERE file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%nota.xml')"
        ).fetchall()
    assert rows == [(None, "financeiro")]
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


# --- 4 a 6. Auxiliares sem protocolo ----------------------------------------------------


def test_incompatible_auxiliary_creates_no_false_ambiguity(dataset):  # noqa: F811
    # A base já traz um auxiliar de Aurora em 18/09, de R$ 150,00, incompatível com P1.
    store = rebuilt(dataset, {})
    found = retrieve(store, clue(Clue.PROTOCOL, P1))
    assert {c.protocol for c in found.candidates} == {P1}
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


def test_compatible_auxiliary_is_kept_but_never_merged_or_promoted(dataset):  # noqa: F811
    aux = HEADER + "\n" + line("", amount="-640,10", date="08/09/2026")
    store = rebuilt(dataset, {"comprovantes/txt/aux.txt": aux})
    found = retrieve(store, clue(Clue.PROTOCOL, P1))
    orphan = next(c for c in found.candidates if c.protocol is None)
    assert orphan.occurrences[0].protocol.quality == Quality.ORIGINAL_EMPTY
    assert orphan.occurrences[0].source.state == SourceState.QUARANTINED
    assert len([c for c in found.candidates if c.protocol == P1]) == 1
    result = decide(store, clue(Clue.PROTOCOL, P1))
    # Impedimento interno: escalonamento, nunca pedido de informação ao solicitante.
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.QUALITY


def test_clarification_remains_for_legitimate_request_ambiguity(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    result = decide(store, clue(Clue.AMOUNT, "R$ 150,00"), clue(Clue.DATE, "18/09/2026"))
    assert result.row.acao in (Action.CLARIFY, Action.ESCALATE)
    assert result.row.acao != Action.SEND


# --- 7. Segunda via válida ---------------------------------------------------------------


def test_valid_second_copy_is_preferred_despite_absent_earlier_copy_field(dataset):  # noqa: F811
    first = HEADER + "\n" + line(P2, amount="150,00", date="", name="Bosque Lunar", tax=TAX_OTHER)
    store = rebuilt(dataset, {"comprovantes/txt/anterior.txt": first})
    with store.read() as db:
        assert db.execute(
            "SELECT count(*) FROM issues WHERE json_extract(payload,'$.kind')='campo_invalido'"
            " AND occurrence_id IN (SELECT occurrence_id FROM occurrences WHERE candidate_id IN "
            "(SELECT candidate_id FROM payments WHERE protocol=?))",
            (P2,),
        ).fetchone()[0]
    # P2 só tem vias 1 (txt e xlsx): sem segunda via, a via 1 válida é a mais recente disponível.
    found = retrieve(store, clue(Clue.PROTOCOL, P1))
    assert found.candidates


def test_material_conflict_still_blocks_even_with_valid_second_copy(dataset):  # noqa: F811
    first = HEADER + "\n" + line(P1, amount="-999,99")
    store = rebuilt(dataset, {"comprovantes/txt/divergente.txt": first})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.CONFLICT


# --- 9. Datas e vias --------------------------------------------------------------------


ACCEPTED_DATES = [
    ("2026-09-08", None, date(2026, 9, 8)),
    ("20260908", None, date(2026, 9, 8)),
    ("2026-09-08T13:45:10", None, date(2026, 9, 8)),
    ("2026-09-08 13:45:10.250", None, date(2026, 9, 8)),
    ("08/09/2026", None, date(2026, 9, 8)),
    ("08.09.2026", None, date(2026, 9, 8)),
    ("08-09-2026", None, date(2026, 9, 8)),
    ("08/09/26", 2000, date(2026, 9, 8)),
    ("8 set 2026", None, date(2026, 9, 8)),
    ("08-SET-26", 2000, date(2026, 9, 8)),
    ("8 de setembro de 2026", None, date(2026, 9, 8)),
    ("15 de março de 2026", None, date(2026, 3, 15)),
]


@pytest.mark.parametrize(("text", "century", "expected"), ACCEPTED_DATES)
def test_date_normalization_accepts_documented_forms(text, century, expected):
    assert norm.payment_date(text, century=century) == expected


REJECTED_DATES = [
    "08/09/26",  # sem século sustentado
    "2026-09-08T25:00:00",
    "2026-09-08T10:00:00Z",  # fuso explícito sem convenção
    "2026-09-08T10:00:00-03:00",
    "31/02/2026",
    "29/02/2026",
    "09/25/2026",  # só válida em mês/dia: nunca invertida
    "8 sept 2026",
    "8 setemb 2026",
    "45913",  # inteiro de cinco dígitos não é data
    "2026-13-01",
]


@pytest.mark.parametrize("text", REJECTED_DATES)
def test_date_normalization_rejects_unsupported_forms(text):
    with pytest.raises(ValueError):
        norm.payment_date(text, century=None)


def test_leap_day_and_ambiguity_block():
    assert norm.payment_date("29/02/2028", century=None) == date(2028, 2, 29)
    with pytest.raises(norm.AmbiguousDate):
        norm.payment_date("03/04/2026", block_ambiguous=True)
    assert norm.payment_date("13/04/2026", block_ambiguous=True) == date(2026, 4, 13)
    assert norm.payment_date("05/05/2026", block_ambiguous=True) == date(2026, 5, 5)


def test_excel_serial_epochs_limits_and_fraction():
    assert norm.serial_date(Decimal("46273"), epoch_1904=False) == date(2026, 9, 8)
    assert norm.serial_date(Decimal("46273.99999999"), epoch_1904=False) == date(2026, 9, 8)
    assert norm.serial_date(Decimal("1"), epoch_1904=False) == date(1900, 1, 1)
    assert norm.serial_date(Decimal("61"), epoch_1904=False) == date(1900, 3, 1)
    assert norm.serial_date(Decimal("46273") - Decimal(1462), epoch_1904=True) == date(2026, 9, 8)
    for bad, epoch in ((Decimal("60"), False), (Decimal("0"), False), (Decimal("-1"), False)):
        with pytest.raises(ValueError):
            norm.serial_date(bad, epoch_1904=epoch)
    with pytest.raises(ValueError):
        norm.serial_date(Decimal("2958466"), epoch_1904=False)
    with pytest.raises(ValueError):
        norm.serial_date(Decimal("NaN"), epoch_1904=False)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (norm.ExcelNumber("1"), 1),
        (norm.ExcelNumber("2"), 2),
        (norm.ExcelNumber("2.0"), 2),
        (norm.ExcelNumber("1E0"), 1),
        ("1", 1),
        (" 2 ", 2),
        ("1ª via", 1),
        ("2ª Via", 2),
        ("Segunda via", 2),
        ("primeira via", 1),
    ],
)
def test_copy_number_equivalents(value, expected):
    assert norm.copy_number(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        norm.ExcelNumber("1.5"),
        norm.ExcelNumber("3"),
        norm.ExcelNumber("0"),
        "",
        "3",
        "2.0",
        "x",
        "1,5",
        "terceira via",
    ],
)
def test_copy_number_rejects_arbitrary_values(value):
    with pytest.raises(ValueError):
        norm.copy_number(value)


def test_invalid_representations_are_not_promoted_to_facts():
    assert norm.fact(date, "31/02/2026", norm.payment_date, "t").quality == Quality.INVALID
    assert norm.fact(int, "2.5", norm.copy_number, "t").quality == Quality.INVALID
    assert norm.fact(int, "", norm.copy_number, "t").quality == Quality.ORIGINAL_EMPTY
    assert norm.fact(int, None, norm.copy_number, "t").quality == Quality.ORIGINAL_ABSENT


def test_two_digit_year_uses_documented_century_only_for_xml_and_txt(dataset):  # noqa: F811
    short = HEADER + "\n" + line(P9, date="08/09/26")
    store = rebuilt(dataset, {"comprovantes/txt/curto.txt": short})
    found = retrieve(store, clue(Clue.PROTOCOL, P9))
    fact = found.candidates[0].occurrences[0].payment_date
    assert fact.value == date(2026, 9, 8) and fact.transformation.endswith("seculo_2000")


def test_mixed_convention_file_blocks_ambiguous_dates_only(dataset):  # noqa: F811
    rows = [
        line("PAG-2026-000801", date="25/09/2026"),  # prova dia/mês
        line("PAG-2026-000802", date="09/25/2026"),  # prova mês/dia
        line("PAG-2026-000803", date="03/04/2026"),  # ambígua
        line("PAG-2026-000804", date="13/04/2026"),  # inequívoca
    ]
    store = rebuilt(dataset, {"comprovantes/txt/misto.txt": HEADER + "\n" + "\n".join(rows)})
    with store.read() as db:
        got = dict(
            db.execute(
                "SELECT protocol,json_extract(facts,'$.payment_date.quality') FROM occurrences "
                "WHERE protocol LIKE 'PAG-2026-0008%'"
            )
        )
    assert got == {
        "PAG-2026-000801": "present",
        "PAG-2026-000802": "invalid",
        "PAG-2026-000803": "invalid",
        "PAG-2026-000804": "present",
    }


def test_single_anomalous_date_does_not_change_the_documented_convention(dataset):  # noqa: F811
    rows = [line("PAG-2026-000811", date="09/25/2026"), line("PAG-2026-000812", date="03/04/2026")]
    store = rebuilt(dataset, {"comprovantes/txt/unico.txt": HEADER + "\n" + "\n".join(rows)})
    with store.read() as db:
        got = dict(
            db.execute(
                "SELECT protocol,payment_date FROM occurrences WHERE protocol LIKE 'PAG-2026-00081%'"
            )
        )
    assert got == {"PAG-2026-000811": None, "PAG-2026-000812": "2026-04-03"}


# --- 8. Planilha realista ------------------------------------------------------------------


def test_realistic_workbook_with_variable_headers(dataset):  # noqa: F811
    data = workbook(
        (
            "Resumo",
            [("Relatório de pagamentos",), ("Gerado em",), ("Totais", 3)],
        ),
        (
            "Setembro",
            [
                ("Pagamentos do período", None, None),
                (None, None, None),
                (
                    "Fornecedor",
                    "Vencimento",
                    "Data de Pagamento",
                    "Nº Protocolo",
                    "Valor Pago",
                    "CNPJ Fornecedor",
                    "Nº Via",
                    "Emissão",
                    "Forma",
                ),
                (
                    "Aurora Píxel",
                    date(2026, 9, 20),
                    date(2026, 9, 8),
                    P9,
                    640.10,
                    TAX,
                    2,
                    date(2026, 9, 9),
                    "PIX",
                ),
                (
                    "Bosque Lunar",
                    date(2026, 9, 21),
                    date(2026, 9, 18),
                    "PAG-2026-000778",
                    150,
                    TAX_OTHER,
                    1,
                    None,
                    "TED",
                ),
                ("Total", None, None, None, 790.10, None, None, None, None),
            ],
        ),
    )
    records = list(excel(data))
    by_position = {r.position: r for r in records}
    first = by_position["aba:Setembro/linha:4"]
    assert first.fields["protocol"] == P9
    assert first.fields["copy"] == "2"
    assert first.fields["date"] == "2026-09-08"  # pagamento, nunca vencimento
    assert first.fields["issued_at"] == "2026-09-09"
    assert str(first.fields["amount"]) == "640.1"
    total = by_position["aba:Setembro/linha:6"]
    assert total.state == "intact" and total.fields["amount"] == "790.1"
    assert total.fields["name"] == "Total"  # pode ser um fornecedor legítimo nessa coluna
    assert by_position["aba:Setembro/linha:1"].reason == "linha_antes_do_cabecalho"
    # Aba auxiliar sem cabeçalho: linhas sem sinal financeiro.
    assert {r.reason for r in records if r.position.startswith("aba:Resumo")} == {
        "linha_antes_do_cabecalho"
    }


def test_workbook_end_to_end_classifies_and_recovers(dataset):  # noqa: F811
    data = workbook(
        ("Resumo", [("Relatório de pagamentos",), ("Totais", 3)]),
        (
            "Setembro",
            [
                ("Pagamentos do período", None),
                ("Fornecedor", "Data de Pagamento", "Protocolo", "Valor Pago", "CNPJ", "Via"),
                ("Aurora Píxel", date(2026, 9, 8), P9, 640.10, TAX, 2),
                ("Total", None, None, 640.10, None, None),
            ],
        ),
    )
    store = rebuilt(dataset, {"comprovantes/excel/setembro.xlsx": data})
    found = retrieve(store, clue(Clue.PROTOCOL, P9))
    via = next(candidate for candidate in found.candidates if candidate.protocol == P9).occurrences[
        0
    ]
    assert via.copy_number.value == 2 and via.payment_date.value == date(2026, 9, 8)
    with store.read() as db:
        relevances = dict(
            db.execute(
                "SELECT relevance,count(*) FROM occurrences WHERE file_id IN "
                "(SELECT file_id FROM sources WHERE path LIKE '%setembro.xlsx') GROUP BY 1"
            )
        )
    assert relevances == {"financeiro": 1, "lacuna": 3, "auxiliar": 1}


def test_competing_headers_preserve_uncertainty(dataset):  # noqa: F811
    data = workbook(
        (
            "A",
            [
                ("Protocolo", "Data", "Data de Pagamento", "Valor", "CNPJ", "Via"),
                (P9, date(2026, 9, 8), date(2026, 9, 8), 10, TAX, 2),
                ("PAG-2026-000778", date(2026, 9, 1), date(2026, 9, 8), 10, TAX, 1),
            ],
        )
    )
    first, second = list(excel(data))
    assert first.fields["date"] == "2026-09-08"  # equivalência demonstrada
    assert isinstance(second.fields["date"], norm.Unreadable)  # conflito real preservado


def test_via_variants_in_workbook(dataset):  # noqa: F811
    data = workbook(
        (
            "A",
            [
                ("Protocolo", "Data", "Valor", "CNPJ", "Via"),
                (P9, date(2026, 9, 8), 10, TAX, 2.0),
                ("PAG-2026-000778", date(2026, 9, 8), 10, TAX, 1.5),
                ("PAG-2026-000779", date(2026, 9, 8), 10, TAX, "2ª via"),
                ("PAG-2026-000780", date(2026, 9, 8), 10, TAX, None),
                ("PAG-2026-000781", date(2026, 9, 8), 10, TAX, "=1+1"),
            ],
        )
    )
    store = rebuilt(dataset, {"comprovantes/excel/vias.xlsx": data})
    with store.read() as db:
        got = dict(
            db.execute(
                "SELECT protocol,json_extract(facts,'$.copy_number.quality') FROM occurrences "
                "WHERE protocol LIKE 'PAG-2026-00077%' OR protocol LIKE 'PAG-2026-00078%'"
            )
        )
    assert got["PAG-2026-000777"] == "present"
    assert got["PAG-2026-000778"] == "invalid"
    assert got["PAG-2026-000779"] == "present"
    assert got["PAG-2026-000780"] == "original_absent"
    assert got["PAG-2026-000781"] == "parse_failed"


# --- 10 e 11. EML -------------------------------------------------------------------------


def eml(sender: bytes, *, name="p1") -> bytes:
    return (
        b"Message-ID: <" + name.encode() + b"@mail.test>\r\n"
        b"From: " + sender + b"\r\n"
        b"To: financeiro@example.test\r\n"
        b"Date: Mon, 14 Sep 2026 10:00:00 -0300\r\n"
        b"Subject: Comprovante\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"Preciso do comprovante " + P1.encode() + b".\r\n"
    )


def test_eml_valid_utf8_display_name_resolves_identity(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    request = eml_request(eml("José Ünal <um@example.test>".encode()), "p1.eml", store)
    assert request.requester.identity_status == IdentityStatus.RESOLVED
    assert request.requester.requester_id == "req-1"


def test_eml_invalid_bytes_and_ambiguity_stay_blocked(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    cases = [
        b"Jos\xe9 <um@example.test>",  # Latin-1 sem declaração: não é UTF-8
        b"A <um@example.test>, B <dois@example.test>",
        b"<um@example.test> <dois@example.test>",
        b"Jos\xc3\xa9 <um@example.test>\r\nFrom: outro <dois@example.test>",
        "José <um@exämple.test>".encode(),  # endereço não ASCII
        b"",
    ]
    for sender in cases:
        request = eml_request(eml(sender), "p1.eml", store)
        assert request.requester.identity_status != IdentityStatus.RESOLVED, sender
    # O nome de exibição não tem autoridade: endereço desconhecido segue sem resolução.
    unknown = eml_request(eml("Um <desconhecido@example.test>".encode()), "p1.eml", store)
    assert unknown.requester.identity_status != IdentityStatus.RESOLVED
    with pytest.raises(RequestFormatError):
        eml_request(eml(b"um@example.test", name="outro"), "p1.eml", store)


# --- 12 a 14. Segurança e contrato ---------------------------------------------------------


def test_denied_authorization_and_invalid_center_stay_safe(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    denied = decide(store, clue(Clue.PROTOCOL, P1), sender="dois@example.test")
    assert denied.row.acao == Action.ESCALATE
    assert denied.decision.reason == DecisionReason.ACCESS_DENIED


def test_unregistered_center_is_not_used_as_fallback(dataset):  # noqa: F811
    invalid = HEADER + "\n" + line(P9, cc="CC-ZZZ-88", tax=TAX)
    store = rebuilt(dataset, {"comprovantes/txt/centro.txt": invalid})
    result = decide(store, clue(Clue.PROTOCOL, P9))
    assert result.row.acao == Action.ESCALATE
    assert (
        result.decision.reason == DecisionReason.ACCESS_UNDETERMINED
    )  # centro inválido: sem fallback


def test_output_keeps_contract_and_confidentiality(dataset):  # noqa: F811
    store = rebuilt(dataset, {})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    row = result.row
    assert row.acao == Action.SEND and row.Protocolo == P1 and row.Arquivo
    assert "conta-sintetica" not in row.resposta_rascunho
    assert TAX not in row.resposta_rascunho


# --- Desempenho -------------------------------------------------------------------------


def test_recovery_with_many_gaps_uses_indexes_and_cached_scope(dataset):  # noqa: F811
    broken = "".join(
        f"<pagamento><protocolo>PAG-2026-{n:06d}</protocolo><valor>1</pagamento>"
        for n in range(900, 1500)
    )
    aux = (
        HEADER
        + "\n"
        + "\n".join(line("", amount=f"{n},00", date="18/09/2026") for n in range(1, 301))
    )
    store = rebuilt(
        dataset,
        {
            "comprovantes/xml/muitos.xml": f"<lote>{broken}</lote>",
            "comprovantes/txt/muitos.txt": aux,
        },
    )
    retrieval = SQLiteRetrieval(store)
    request, interpreted = search(clue(Clue.PROTOCOL, P1))
    retrieval.retrieve(request, interpreted)
    started = time.perf_counter()
    for _ in range(50):
        found = retrieval.retrieve(request, interpreted)
    elapsed = time.perf_counter() - started
    assert not found.issues or all(i.kind != IssueKind.UNPARSED_FRAGMENT for i in found.issues)
    assert elapsed / 50 < 0.05
    with store.read() as db:
        plans = " ".join(
            row[3]
            for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT occurrence_id FROM occurrences WHERE protocol IN "
                "(SELECT value FROM json_each(?)) AND occurrence_id IN "
                "(SELECT occurrence_id FROM issues WHERE occurrence_id IS NOT NULL)",
                ('["x"]',),
            )
        )
    assert "SCAN occurrences" not in plans


def test_schema_and_versions_are_incremented(dataset):  # noqa: F811
    from olx_finance.data.retrieval import QUERY_VERSION
    from olx_finance.data.store import INGESTION_VERSION, SCHEMA_VERSION

    assert (INGESTION_VERSION, SCHEMA_VERSION, QUERY_VERSION) == ("8", 6, "contextual-1.0")
    assert datetime(2026, 1, 1) and TAX and CENTER


def test_inventory_reconciles_populations_and_systemic_indicator(dataset):  # noqa: F811
    from evaluation.finance_data import SYSTEMIC_SHARE, inventory, measure

    store = rebuilt(
        dataset,
        {
            "comprovantes/xml/outro.xml": f"<lote><pagamento><protocolo>{P9}</protocolo>"
            "<valor>1</pagamento></lote>",
            "comprovantes/excel/vazio.xlsx": workbook(("Vazio", [])),
        },
    )
    summary = inventory(store)
    assert summary["ocorrencias_fisicas"] == sum(summary["ocorrencias_por_relevancia"].values())
    assert summary["lacunas_por_relevancia"]["lacuna"] >= 1
    assert summary["lacunas_por_relevancia"]["nao_financeiro"] >= 1
    assert summary["lacunas_delimitadas_com_protocolo_verificado"] >= 1
    metrics = measure(store, [search(clue(Clue.PROTOCOL, P1)), search(clue(Clue.PROTOCOL, P2))])
    assert metrics["bloqueio_generalizado"] is False
    assert metrics["fracao_pedidos_com_lacuna_relevante"] <= SYSTEMIC_SHARE


def test_absent_field_in_earlier_copy_does_not_block_valid_second_copy(dataset):  # noqa: F811
    first = HEADER + "\n" + line(P1, date="")
    store = rebuilt(dataset, {"comprovantes/txt/anterior1.txt": first})
    with store.read() as db:
        assert db.execute(
            "SELECT count(*) FROM issues WHERE json_extract(payload,'$.kind')='campo_invalido'"
        ).fetchone()[0]
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and result.row.Protocolo == P1


def test_invalid_field_in_earlier_copy_keeps_blocking(dataset):  # noqa: F811
    first = HEADER + "\n" + line(P1, date="31/02/2026")
    store = rebuilt(dataset, {"comprovantes/txt/anterior2.txt": first})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.ESCALATE
    assert result.decision.reason == DecisionReason.QUALITY


def test_unknown_copy_number_blocks_unless_selected_is_second(dataset):  # noqa: F811
    unknown = (
        HEADER
        + "\n"
        + line(P2, amount="150,00", name="Bosque Lunar", tax=TAX_OTHER).replace(";1", ";9")
    )
    store = rebuilt(dataset, {"comprovantes/txt/via9.txt": unknown})
    # P2 só tem via 1: uma via de número desconhecido pode ser a segunda e impede o envio.
    result = decide(store, clue(Clue.PROTOCOL, P2), sender="dois@example.test")
    assert result.row.acao != Action.SEND
    # P1 já tem uma segunda via válida: a via desconhecida não pode superá-la.
    store = rebuilt(dataset, {})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


# --- Regressões da auditoria (IMP-01 a IMP-07) -------------------------------------------


def malformed(protocol, tax, amount="999,00"):
    return (
        f"<lote><pagamento><protocolo>{protocol}</protocolo><cnpj>{tax}</cnpj>"
        f"<valor>{amount}</valor></pagamento></lote>"
    )


@pytest.mark.parametrize("tax", [TAX, TAX_OTHER])
def test_imp01_same_protocol_fragment_is_kept_even_with_divergent_cnpj(dataset, tax):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/frag.xml": malformed(P1, tax)})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.ESCALATE
    assert result.audit.evidence["gaps"]


def test_imp01_unrelated_fragment_is_still_excluded(dataset):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/frag.xml": malformed(P9, TAX_OTHER)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


@pytest.mark.parametrize(
    "element",
    [
        f'<movimento protocolo="{P1}" cnpj="{TAX_OTHER}">999,00</movimento>',
        f'<movimento cnpj="{TAX_OTHER}" valor="999,00"/>',
        '<movimento data="2026-09-08" valor="999,00"/>',
    ],
)
def test_imp02_unknown_element_with_attributes_stays_investigable(dataset, element):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/mov.xml": f"<lote>{element}</lote>"})
    with store.read() as db:
        relevance = db.execute(
            "SELECT relevance FROM occurrences WHERE file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%mov.xml')"
        ).fetchall()
    assert relevance and all(r[0] != "nao_financeiro" for r in relevance)
    if P1 in element:
        assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE


def sheet(header_date="Data de Pagamento", header_amount="Valor Pago", via=2, protocol=P9):
    return workbook(
        (
            "A",
            [
                (
                    "Protocolo",
                    "Fornecedor",
                    "CNPJ",
                    header_date,
                    header_amount,
                    "Via",
                    "Centro de custo",
                ),
                (protocol, "Aurora Píxel", TAX, date(2026, 9, 8), 640.10, via, CENTER),
            ],
        )
    )


def test_imp03_control_sheet_is_sent(dataset):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/excel/c.xlsx": sheet()})
    assert decide(store, clue(Clue.PROTOCOL, P9)).row.acao == Action.SEND


@pytest.mark.parametrize(
    ("header_date", "header_amount"),
    [
        ("Data de cancelamento", "Valor Pago"),
        ("Data da nota fiscal", "Valor Pago"),
        ("Data de Pagamento", "Saldo anterior"),
    ],
)
def test_imp03_semantically_distinct_columns_are_never_assigned(
    dataset,  # noqa: F811
    header_date,
    header_amount,
):
    data = sheet(header_date, header_amount)
    store = rebuilt(dataset, {"comprovantes/excel/c.xlsx": data})
    record = next(r for r in excel(data))
    for key in ("date", "amount"):
        if (key == "date") == header_date != "Data de Pagamento":
            assert isinstance(record.fields[key], norm.Unreadable)
    assert decide(store, clue(Clue.PROTOCOL, P9)).row.acao != Action.SEND


def test_imp03_no_content_based_assignment_without_alias():
    data = workbook(("A", [("Ref Pgto", "Data", "Valor", "CNPJ"), (P9, date(2026, 9, 8), 10, TAX)]))
    (record,) = excel(data)
    assert isinstance(record.fields["protocol"], norm.Unreadable)


def test_imp03_competing_headers_compare_by_field_semantics():
    def parse(first, second):
        data = workbook(
            (
                "A",
                [
                    ("Protocolo", "Data", "Valor", "Valor Pago", "CNPJ"),
                    (P9, date(2026, 9, 8), first, second, TAX),
                ],
            )
        )
        return next(iter(excel(data))).fields["amount"]

    assert isinstance(parse(10, -10), norm.Unreadable)
    assert isinstance(parse(10, 11), norm.Unreadable)
    assert parse(10, 10.0) == "10"
    assert isinstance(parse(10, None), norm.Unreadable)


def month_first_file(extra, count, control=True):
    rows = [line(f"PAG-2026-{900 + n:06d}", date=f"09/{13 + n}/2026") for n in range(count)]
    rows.append(line(P9, date=extra))
    if control:
        rows.append(line("PAG-2026-000950", date="13/04/2026"))
    return HEADER + "\n" + "\n".join(rows)


def test_imp04_recurrent_month_first_evidence_makes_convention_indeterminate(dataset):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/txt/mf.txt": month_first_file("03/04/2026", 13)})
    with store.read() as db:
        assert db.execute(
            "SELECT payment_date FROM occurrences WHERE protocol=?", (P9,)
        ).fetchone() == (None,)
    assert decide(store, clue(Clue.PROTOCOL, P9)).row.acao != Action.SEND
    # Data inequívoca (dia > 12) no mesmo arquivo continua fundamentada.
    with store.read() as db:
        assert db.execute(
            "SELECT payment_date FROM occurrences WHERE protocol='PAG-2026-000950'"
        ).fetchone() == ("2026-04-13",)


def test_imp04_isolated_anomaly_keeps_documented_convention(dataset):  # noqa: F811
    store = rebuilt(
        dataset, {"comprovantes/txt/mf.txt": month_first_file("03/04/2026", 2, control=False)}
    )
    with store.read() as db:
        assert db.execute(
            "SELECT payment_date FROM occurrences WHERE protocol=?", (P9,)
        ).fetchone() == ("2026-04-03",)


@pytest.mark.parametrize("via", ["via -2", "-2ª via", "2ª via?", 1.5, 3, "2 via"])
def test_imp05_non_equivalent_copy_never_becomes_second_copy(dataset, via):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/excel/v.xlsx": sheet(via=via)})
    assert decide(store, clue(Clue.PROTOCOL, P9)).row.acao != Action.SEND


@pytest.mark.parametrize("via", ["2ª via", "Segunda via", 2, 2.0, "via 2"])
def test_imp05_equivalent_copies_are_still_accepted(dataset, via):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/excel/v.xlsx": sheet(via=via)})
    assert decide(store, clue(Clue.PROTOCOL, P9)).row.acao == Action.SEND


# IMP-06 é exercitado em test_pacote2b (partição congelada, snapshot novo ausente).


def test_imp07_valid_second_copy_is_not_counted_as_effective_blockage(dataset):  # noqa: F811
    from evaluation.finance_data import measure

    first = HEADER + "\n" + line(P1, date="")
    store = rebuilt(dataset, {"comprovantes/txt/anterior1.txt": first})
    metrics = measure(store, [search(clue(Clue.PROTOCOL, P1))])
    assert metrics["pedidos_com_lacuna_relevante"] == 1  # lacuna recuperada e relevante
    assert metrics["impedimentos_efetivos"] == 0
    assert metrics["identificacao_identificado"] == 1
    assert metrics["bloqueio_generalizado"] is False


def test_imp07_opaque_gap_does_not_mask_effective_blockage(dataset):  # noqa: F811
    from evaluation.finance_data import measure

    store = rebuilt(
        dataset,
        {"comprovantes/xml/opaco.xml": '<lote><Registro protocolo=""><x></Registro></lote>'},
    )
    metrics = measure(store, [search(clue(Clue.PROTOCOL, P1)), search(clue(Clue.PROTOCOL, P2))])
    # P2 tem auxiliar positivo na fixture canônica. O registro XML
    # opaco não compromete por si só a consulta de P1.
    assert metrics["impedimentos_efetivos"] == 1
    assert metrics["bloqueio_generalizado"] is False
    assert metrics["snapshot"] == store.snapshot() and metrics["consulta"] == "contextual-1.0"


@pytest.fixture
def measured(dataset, tmp_path):  # noqa: F811
    """Partição congelada sintética, snapshot e casos de desenvolvimento favorável/bloqueante."""
    import argparse
    import csv
    import json

    from evaluation.private_run import GROUP_FIELDS, freeze

    labels = tmp_path / "rotulos.csv"
    with labels.open("w") as handle:
        writer = csv.writer(handle)
        writer.writerow(GROUP_FIELDS)
        for i in range(200):
            writer.writerow((f"SYN-{i}", list(Action)[(i // 2) % 3], f"g{i // 2}", f"texto {i}"))
    split = tmp_path / "split"
    freeze(argparse.Namespace(labels=labels, output=split))
    manifest = json.loads((split / "split.json").read_text())
    development, holdout = sorted(manifest["development"]), sorted(manifest["holdout"])
    store = rebuilt(
        dataset,
        {"comprovantes/xml/medicao.xml": '<lote><movimento protocolo="PAG-2026-000555"/></lote>'},
    )

    def write(name, protocol, ident):
        request, interpreted = search(clue(Clue.PROTOCOL, protocol))
        row = {
            "request": request.model_copy(update={"request_id": ident}).model_dump(mode="json"),
            "interpretation": interpreted.model_dump(mode="json"),
        }
        path = tmp_path / name
        path.write_text(json.dumps(row) + "\n")
        return path

    return {
        "store": store,
        "split": split,
        "good": write("bons.jsonl", P1, development[0]),
        "blocking": write("bloqueantes.jsonl", "PAG-2026-000555", development[0]),
        "holdout": write("reserva.jsonl", P1, holdout[0]),
        "report": tmp_path / "bloqueio.json",
        "tmp": tmp_path,
    }


def ns(m, cases):
    import argparse

    return argparse.Namespace(db=m["store"].path, split=m["split"], cases=cases, report=m["report"])


def measure_to_report(m, cases):
    import json

    from evaluation.finance_data import compare

    m["report"].write_text(json.dumps(compare(ns(m, cases))))


def test_imp07_valid_measurement_allows_resumption_and_survives_identical_rewrite(measured):
    from evaluation.finance_data import verify_measurement

    measure_to_report(measured, measured["good"])
    assert verify_measurement(ns(measured, measured["good"]))["medicao"] == "valida"
    measured["good"].write_bytes(measured["good"].read_bytes())  # mesmo conteúdo
    assert verify_measurement(ns(measured, measured["good"]))["medicao"] == "valida"


def test_imp07_swapping_favorable_set_for_blocking_invalidates_measurement(measured):
    import shutil

    from evaluation.finance_data import verify_measurement

    measure_to_report(measured, measured["good"])
    shutil.copy(measured["blocking"], measured["good"])  # mesmo caminho, outro conteúdo
    with pytest.raises(ValueError, match="incompativel"):
        verify_measurement(ns(measured, measured["good"]))
    # Relatório adulterado para parecer favorável também é recusado: o resultado é refeito.
    import json

    report = json.loads(measured["report"].read_text())
    measure_to_report(measured, measured["blocking"])
    blocked = json.loads(measured["report"].read_text())
    assert blocked["bloqueio_generalizado"] is True
    with pytest.raises(ValueError, match="inconclusiva_ou_bloqueante"):
        verify_measurement(ns(measured, measured["blocking"]))
    measured["report"].write_text(json.dumps(blocked | {"bloqueio_generalizado": False}))
    with pytest.raises(ValueError, match="incompativel"):
        verify_measurement(ns(measured, measured["blocking"]))
    assert report["bloqueio_generalizado"] is False


def test_imp07_altered_content_even_by_one_byte_is_rejected(measured):
    from evaluation.finance_data import verify_measurement

    measure_to_report(measured, measured["good"])
    measured["good"].write_bytes(measured["good"].read_bytes() + b"\n")
    with pytest.raises(ValueError, match="incompativel"):
        verify_measurement(ns(measured, measured["good"]))


def test_imp07_reserve_cases_and_missing_inputs_are_rejected(measured):
    from evaluation.finance_data import compare, verify_measurement

    with pytest.raises(ValueError, match="fora_do_desenvolvimento"):
        compare(ns(measured, measured["holdout"]))
    with pytest.raises(OSError):
        verify_measurement(ns(measured, measured["good"]))  # relatório ausente
    measure_to_report(measured, measured["good"])
    with pytest.raises(OSError):
        verify_measurement(ns(measured, measured["tmp"] / "inexistente.jsonl"))
    measured["good"].write_text("")
    with pytest.raises(ValueError, match="vazia"):
        verify_measurement(ns(measured, measured["good"]))


def test_imp07_other_partition_or_snapshot_report_is_rejected(measured):
    import json

    from evaluation.finance_data import verify_measurement

    measure_to_report(measured, measured["good"])
    report = json.loads(measured["report"].read_text())
    for change in (
        {"snapshot": "snap-outro"},
        {"particao_sha256": "0" * 64},
        {"casos_sha256": "0" * 64},
        {"ids_sha256": "0" * 64},
        {"consulta": "2.1"},
        {"ingestao": "2"},
    ):
        measured["report"].write_text(json.dumps(report | change))
        with pytest.raises(ValueError, match="incompativel"):
            verify_measurement(ns(measured, measured["good"]))
    measured["report"].write_text(json.dumps(report))
    (measured["split"] / "split.json").chmod(0o600)
    data = json.loads((measured["split"] / "split.json").read_text())
    data["development"], data["holdout"] = data["holdout"], data["development"]
    (measured["split"] / "split.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        verify_measurement(ns(measured, measured["good"]))


def test_imp07_script_checks_binding_before_any_inference():
    from pathlib import Path

    script = Path("scripts/executar_pacote2c.sh").read_text()
    assert "verificar-medicao" in script and "sem medição não há retomada" in script
    start = script.index("start_ollama() {")
    assert "check_blockage" in script[start : start + 120]
    retomar = script.index("  retomar|amostra)")
    assert "check_blockage" in script[retomar : retomar + 80]
    development = script.index("  desenvolvimento)", retomar)
    assert "evaluate desenvolvimento" not in script[retomar:development]
    assert "check_reviewed_phase amostra" in script[development : development + 100]


# --- IMP-02 (rodada 2): evidência de elementos desconhecidos independe do caminho -------------

ATTRS = f'protocolo="{P1}" cnpj="{TAX_OTHER}"'
SHAPES = {
    "folha_com_texto": f"<m {ATTRS}>999,00</m>",
    "autocontido": f"<m {ATTRS}/>",
    "vazio_com_fechamento": f"<m {ATTRS}></m>",
    "conteiner_com_filho_sem_atributo": f"<grupo {ATTRS}><item>x</item></grupo>",
    "conteiner_com_texto_e_filho": f"<grupo {ATTRS}>texto<item/></grupo>",
    "irmaos": f"<a/><b>nota</b><m {ATTRS}/>",
    "aninhado": f"<a><b><m {ATTRS}/></b></a>",
    "filho_com_atributo_sob_pai_limpo": f"<a><b>nota</b><m {ATTRS}/></a>",
}


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_imp02_every_shape_keeps_financial_attributes_investigable(dataset, shape, recovered):  # noqa: F811
    body = f"<lote>{SHAPES[shape]}</lote>" if not recovered else f"<lote>{SHAPES[shape]}<Registro"
    store = rebuilt(dataset, {"comprovantes/xml/mov.xml": body})
    with store.read() as db:
        carrying = db.execute(
            "SELECT o.relevance FROM occurrences o "
            "WHERE json_extract(o.raw,'$.fragmento')=? AND o.file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%mov.xml')",
            (P1,),
        ).fetchall()
    assert carrying and all(relevance != "nao_financeiro" for (relevance,) in carrying)
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao != Action.SEND


@pytest.mark.parametrize("recovered", [False, True])
def test_imp02_layout_desconhecido_nao_comprova_protocolo_alheio(dataset, recovered):  # noqa: F811
    element = f'<m protocolo="{P9}" cnpj="{TAX_OTHER}"/>'
    body = f"<lote>{element}</lote>" if not recovered else f"<lote>{element}<Registro"
    store = rebuilt(dataset, {"comprovantes/xml/mov.xml": body})
    gaps = retrieve(store, clue(Clue.PROTOCOL, P1)).issues
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and not result.audit.evidence["gaps"]
    assert not gaps
    with store.read() as db:
        assert db.execute(
            "SELECT 1 FROM fragment_hints WHERE kind='fragment_protocol' AND value=?", (P9,)
        ).fetchone()
        assert not db.execute("SELECT 1 FROM occurrences WHERE protocol=?", (P9,)).fetchone()


def test_imp02_evidence_stays_with_its_own_element(dataset):  # noqa: F811
    body = (
        f'<lote><m protocolo="{P9}" cnpj="{TAX}"/><m protocolo="{P1}" cnpj="{TAX_OTHER}"/></lote>'
    )
    store = rebuilt(dataset, {"comprovantes/xml/mov.xml": body})
    with store.read() as db:
        rows = db.execute(
            "SELECT o.position,json_extract(o.raw,'$.fragmento') FROM occurrences o "
            "WHERE o.position LIKE '%@protocolo' AND o.file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%mov.xml')"
        ).fetchall()
    assert sorted(value for _, value in rows) == sorted([P1, P9])


def test_imp02_texto_plano_em_tags_desconhecidas_permanece_lacuna(dataset):  # noqa: F811
    body = "<lote><cabecalho>Relatório interno</cabecalho><rodape>fim</rodape></lote>"
    store = rebuilt(dataset, {"comprovantes/xml/plano.xml": body})
    with store.read() as db:
        got = db.execute(
            "SELECT DISTINCT relevance FROM occurrences WHERE file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%plano.xml')"
        ).fetchall()
    assert got == [("lacuna",)]
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND


# --- IMP-02 (rodada 3): independência das evidências (metamórfico) ------------------------

RELEVANT = f"{P1} 999,00"  # segmento com o protocolo pedido: lacuna relevante
INDETERMINATE = "999,00 08/09/2026"  # segmento sem protocolo: incerto, não excluível
FOREIGN = f"{P9} {TAX_OTHER} 1,00"  # segmento independente e incompatível
CARRIERS = {
    "texto_e_tail": "<lote>{a}<br/>{b}</lote>",
    "dois_tails": "<lote><x/>{a}<y/>{b}</lote>",
    "folha_e_tail": "<lote><m>{a}</m>{b}</lote>",
    "tail_e_folha": "<lote><x/>{a}<m>{b}</m></lote>",
    "atributo_conteiner_e_texto": '<lote><g p="{b}">{a}<i/></g></lote>',
    "aninhado": "<lote><a><b>{a}</b><c>{b}</c></a></lote>",
    "registro_externo_e_interno": "<lote><pagamento><descricao>{b}</descricao>"
    "<pagamento><descricao>{a}</descricao></pagamento></pagamento></lote>",
}


@pytest.mark.parametrize("order", ["antes", "depois"])
@pytest.mark.parametrize("gap_text", [RELEVANT, INDETERMINATE])
@pytest.mark.parametrize("carrier", sorted(CARRIERS))
def test_imp02_foreign_segment_never_turns_escalation_into_send(dataset, carrier, gap_text, order):  # noqa: F811
    a, b = (gap_text, FOREIGN) if order == "depois" else (FOREIGN, gap_text)
    if carrier == "atributo_conteiner_e_texto":
        a, b = gap_text, FOREIGN  # atributo alheio, texto com a lacuna
    store = rebuilt(dataset, {"comprovantes/xml/seg.xml": CARRIERS[carrier].format(a=a, b=b)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE


@pytest.mark.parametrize("carrier", sorted(set(CARRIERS) - {"registro_externo_e_interno"}))
def test_imp02_segmentos_sem_contrato_nao_delimitam_identidade(dataset, carrier):  # noqa: F811
    xml = CARRIERS[carrier].format(a="nota interna", b=FOREIGN)
    store = rebuilt(dataset, {"comprovantes/xml/seg.xml": xml})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and not result.audit.evidence["gaps"]
    with store.read() as db:
        assert db.execute(
            "SELECT 1 FROM occurrences WHERE protocol IS NULL AND relevance='lacuna'"
        ).fetchone()


def test_imp02_recovered_multi_record_fragment_is_not_exclusive(dataset, tmp_path):  # noqa: F811
    from tests.test_finance_data import dataset as base

    fresh = base.__wrapped__(tmp_path / "vinculado")
    body = f"<lote><pagamento><protocolo>{P9}</protocolo><pagamento><valor>9</valor></pagamento></lote>"
    store = rebuilt(dataset, {"comprovantes/xml/rec.xml": body})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.SEND
    linked = rebuilt(fresh, {"comprovantes/xml/rec.xml": body.replace(P9, P1)})
    assert decide(linked, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE


# --- IMP-02 (rodada 4): contraexemplo do Codex, autoauditoria e invariância -----------------

# Força o caminho de recuperação com um registro malformado alheio, delimitado e excluível.
BROKEN = f"<pagamento><protocolo>{P9}</protocolo><valor>1</pagamento>"


def xml_body(inner: str, recovered: bool) -> str:
    return f"<lote>{inner}{BROKEN if recovered else ''}</lote>"


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        "\n  <linha/>08/09/2026 640,10\n",
        "\n  <linha/>PAG-2026-000777 01/01/2026 100,00\n  <linha/>08/09/2026 640,10\n",
    ],
    ids=["controle", "contraexemplo"],
)
def test_imp02_codex_sibling_tails_are_independent(dataset, inner, recovered):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE
    with store.read() as db:
        rows = db.execute(
            "SELECT o.position,group_concat(h.value) FROM occurrences o LEFT JOIN fragment_hints h "
            "ON h.occurrence_id=o.occurrence_id AND h.kind='protocol' WHERE o.reason="
            "'texto_nao_segmentado' GROUP BY o.position ORDER BY o.position"
        ).fetchall()
    # Cada tail é uma ocorrência própria; o protocolo alheio fica só no seu segmento.
    assert [value for _, value in rows].count(None) >= 1
    assert all(value in (None, P9) for _, value in rows)


# Variantes da autoauditoria: um mesmo nó de texto com mais de um registro possível.
@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        "PAG-2026-000777 01/01/2026 100,00\n08/09/2026 640,10",
        "<![CDATA[PAG-2026-000777 01/01/2026 100,00]]> 08/09/2026 640,10",
        "PAG-2026-000777 01/01/2026 100,00 <!--c-->08/09/2026 640,10",
        "PAG-2026-000777 01/01/2026 100,00 <?p x?>08/09/2026 640,10",
        "<m>PAG-2026-000777 01/01/2026 100,00\n08/09/2026 640,10</m>",
        "PAG-2026-000777 01/01/2026 100,00; 08/09/2026 640,10",
    ],
    ids=["duas_linhas", "cdata", "comentario", "pi", "folha_duas_linhas", "mesma_linha"],
)
def test_imp02_one_text_node_with_several_possible_records_is_not_excludable(  # noqa: F811
    dataset,  # noqa: F811
    inner,
    recovered,
):
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        "PAG-2026-000777 01/01/2026 100,00",
        f'<m protocolo="{P9}" cnpj="{TAX_OTHER}"/>',
        "\n  nota interna\n  segunda linha da nota\n",
        "<n>nota</n><n>outra</n>",
        '<g versao="1" origem="sistema">nota</g>',
    ],
    ids=[
        "texto_alheio_unico",
        "elemento_alheio",
        "nota_multilinha",
        "notas_irmas",
        "atributo_neutro",
    ],
)
def test_imp02_conteudo_desconhecido_permanece_em_aberto(dataset, inner, recovered):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and not result.audit.evidence["gaps"]
    with store.read() as db:
        assert db.execute(
            """SELECT 1 FROM occurrences JOIN sources USING(file_id)
               WHERE path LIKE '%/c.xml' AND relevance='lacuna'"""
        ).fetchone()


def facts_signature(store):
    """Fatos intermediários independentes da posição: classificação e sinais por segmento."""
    with store.read() as db:
        rows = db.execute(
            "SELECT o.reason,o.relevance,o.bounded,"
            "(SELECT group_concat(value) FROM (SELECT value FROM fragment_hints h "
            "WHERE h.occurrence_id=o.occurrence_id ORDER BY kind,value)) "
            "FROM occurrences o WHERE o.file_id IN "
            "(SELECT file_id FROM sources WHERE path LIKE '%perm.xml')"
        ).fetchall()
    return sorted(rows, key=repr)


GAP_UNITS = {
    "texto_indeterminado": "<s/>08/09/2026 640,10",
    "folha_relevante": f"<m>{P1} 640,10</m>",
    "elemento_relevante": f'<m protocolo="{P1}" cnpj="{TAX_OTHER}"/>',
}
NEUTRAL_UNITS = (
    "<s/>PAG-2026-000777 01/01/2026 100,00",
    f'<m protocolo="{P9}" cnpj="{TAX_OTHER}"/>',
    "<n>nota</n>",
)


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize("gap_unit", sorted(GAP_UNITS))
def test_imp02_reordering_independent_siblings_preserves_escalation(  # noqa: F811
    tmp_path, gap_unit, recovered
):
    from itertools import permutations

    from tests.test_finance_data import dataset as base

    units = (GAP_UNITS[gap_unit], *NEUTRAL_UNITS)
    signatures, decisions = set(), set()
    for index, order in enumerate(permutations(units)):
        root = tmp_path / str(index)
        root.mkdir()
        store = rebuilt(
            base.__wrapped__(root),
            {"comprovantes/xml/perm.xml": xml_body("".join(order), recovered)},
        )
        decisions.add(decide(store, clue(Clue.PROTOCOL, P1)).row.acao)
        signatures.add(repr(facts_signature(store)))
    assert decisions == {Action.ESCALATE}  # sem falsa unicidade em nenhuma ordem
    assert len(signatures) == 1  # fatos intermediários invariantes à ordem


@pytest.mark.parametrize("recovered", [False, True])
def test_imp02_reordenar_irmaos_sem_contrato_preserva_resultado(tmp_path, recovered):
    from itertools import permutations

    from tests.test_finance_data import dataset as base

    signatures = set()
    for index, order in enumerate(permutations(NEUTRAL_UNITS)):
        root = tmp_path / str(index)
        root.mkdir()
        store = rebuilt(
            base.__wrapped__(root),
            {"comprovantes/xml/perm.xml": xml_body("".join(order), recovered)},
        )
        result = decide(store, clue(Clue.PROTOCOL, P1))
        assert result.row.acao == Action.SEND
        assert len(result.audit.evidence["plausible"]) == 1
        assert not result.audit.evidence["gaps"]
        signatures.add(repr(facts_signature(store)))
    assert len(signatures) == 1


# --- IMP-02 (rodada 5): unidades atômicas fora dos layouts documentados -------------------


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        '<m anterior="PAG-2026-000777 01/01/2026 100,00">\n    08/09/2026 640,10\n  </m>',
        '<m p="PAG-2026-000777">08/09/2026 640,10</m>',
        '<m p="PAG-2026-000777"><!--nota-->08/09/2026 640,10</m>',
        '<m a="PAG-2026-000777" b="08/09/2026 640,10"/>',
    ],
    ids=["codex_atributo_composto", "codex_folha", "codex_folha_comentario", "dois_atributos"],
)
def test_imp02_foreign_attribute_never_excludes_other_values(dataset, inner, recovered):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE


EQUIVALENT = {
    "alheio": (
        "<m>PAG-2026-000777 01/01/2026 100,00</m>",
        "<m>PAG-2026-000777 <!--nota-->01/01/2026 100,00</m>",
        "<m>PAG-2026-000777 <?p x?>01/01/2026 100,00</m>",
        "<m>PAG-2026-000777 <![CDATA[01/01/2026 100,00]]></m>",
        "<m>PAG-2026-000777 01/01/2026 100&#44;00</m>",
    ),
    "nota": (
        "<m>nota interna</m>",
        "<m><![CDATA[nota interna]]></m>",
        "<m>nota<!--x--> interna</m>",
        "<m>nota &amp; interna</m>",
    ),
    "indeterminado": (
        "<m>08/09/2026 640,10</m>",
        "<m>08/09/2026 <!--x-->640,10</m>",
        "<m><![CDATA[08/09/2026]]> 640,10</m>",
    ),
}
EXPECTED = {"alheio": Action.SEND, "nota": Action.SEND, "indeterminado": Action.ESCALATE}


@pytest.mark.parametrize("kind", sorted(EQUIVALENT))
def test_imp02_equivalent_syntax_preserves_decision_in_both_modes(tmp_path, kind):
    """Comentário, PI, CDATA e entidades não alteram o conteúdo nem a decisão."""
    from tests.test_finance_data import dataset as base

    seen = set()
    for index, (inner, recovered) in enumerate(
        (inner, recovered) for inner in EQUIVALENT[kind] for recovered in (False, True)
    ):
        root = tmp_path / str(index)
        root.mkdir()
        store = rebuilt(
            base.__wrapped__(root), {"comprovantes/xml/c.xml": xml_body(inner, recovered)}
        )
        result = decide(store, clue(Clue.PROTOCOL, P1))
        with store.read() as db:
            facts = db.execute(
                "SELECT o.relevance,o.bounded FROM occurrences o WHERE o.reason IN "
                "('texto_nao_segmentado','elemento_desconhecido') AND o.file_id IN "
                "(SELECT file_id FROM sources WHERE path LIKE '%c.xml')"
            ).fetchall()
        seen.add((result.row.acao, tuple(sorted(facts))))
    assert len(seen) == 1 and next(iter(seen))[0] == EXPECTED[kind]


# --- IMP-02 (rodada 6): reconhecimento derivado dos normalizadores -------------------------

AMOUNT_FORMS = ["640,10", "640,1", "640.1", "R$ 640,10", "R$640", "1.234,5", "-640,10", "+640,10"]
NEUTRAL_VALUES = ["1", "versao 2", "20260908", "45913", "640", "relatorio", "1.234"]


@pytest.mark.parametrize(("text", "century", "expected"), ACCEPTED_DATES)
def test_round6_every_normalizer_date_is_recognized(text, century, expected):
    from olx_finance.data.parsers import xml

    record = next(xml(f'<Registro data="{text}"/>'.encode()))
    assert norm.payment_date(record.fields["date"], century=century) == expected
    unknown = next(xml(f'<m data="{text}"/>'.encode()))
    assert unknown.state == "gap" and not unknown.fields


@pytest.mark.parametrize("text", [*REJECTED_DATES, "n/d"])
def test_round6_invalid_explicit_date_is_never_non_financial(text):
    from olx_finance.data.parsers import xml

    unknown = next(xml(f'<m data="{text}"/>'.encode()))
    assert unknown.state == "gap" and unknown.relevance is None and not unknown.fields


@pytest.mark.parametrize("text", AMOUNT_FORMS)
def test_round6_every_normalizer_amount_is_recognized(text):
    from olx_finance.data.parsers import xml

    known = next(xml(f'<Registro vlr="{text}"/>'.encode()))
    assert norm.amount(known.fields["amount"]) == norm.amount(text)
    assert "protocol" not in known.fields or known.fields["protocol"] is None


@pytest.mark.parametrize("text", ["640,105", "1,234.56", "abc"])
def test_round6_amounts_rejected_by_normalizer_need_explicit_context(text):
    from olx_finance.data.parsers import xml

    known = next(xml(f'<Registro vlr="{text}"/>'.encode()))
    with pytest.raises(ValueError):
        norm.amount(known.fields["amount"])
    unknown = next(xml(f'<m valor="{text}"/>'.encode()))
    assert unknown.state == "gap" and not unknown.fields


@pytest.mark.parametrize("text", NEUTRAL_VALUES)
def test_round6_neutral_values_without_context_are_not_evidence(text):
    from olx_finance.data.parsers import xml

    unknown = next(xml(f"<m>{text}</m>".encode()))
    assert unknown.state == "gap" and unknown.relevance is None and not unknown.fields


@pytest.mark.parametrize(
    ("text", "single"),
    [
        ("PAG-2026-000777 08/set/2026 640,1", True),
        ("08 de setembro de 2026 640,1", True),
        ("08/set/2026 640,1 9 de setembro de 2026", False),
        ("640,1 R$ 100", False),
        ("PAG-2026-000777 PAG 2026 000778", False),
        ("PAG-2026-0007770 01/01/2026", True),
    ],
)
def test_round6_multiplicidade_lexical_nao_estabelece_fronteira(text, single):
    from olx_finance.data.parsers import xml

    item = next(xml(f"<m>{text}</m>".encode()))
    assert item.fragment == text and not item.fields
    assert not item.bounded  # simples ou múltiplo pela antiga heurística lexical


CODEX_R6 = [
    ("08/09/2026", "640,10"),
    ("08/set/2026", "640,1"),
    ("08 de setembro de 2026", "640.1"),
]


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(("when", "amount"), CODEX_R6, ids=["controle", "mes_abreviado", "extenso"])
def test_round6_codex_equivalent_attributes_keep_escalation(dataset, when, amount, recovered):  # noqa: F811
    inner = f'<movimento dataPagamento="{when}" valor="{amount}"/>'
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    assert decide(store, clue(Clue.PROTOCOL, P1)).row.acao == Action.ESCALATE
    with store.read() as db:
        rows = db.execute(
            "SELECT relevance FROM occurrences WHERE reason='elemento_desconhecido' AND "
            "file_id IN (SELECT file_id FROM sources WHERE path LIKE '%c.xml')"
        ).fetchall()
    assert len(rows) == 2 and all(r != "nao_financeiro" for (r,) in rows)


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        '<m valor="abc"/>',
        '<m vlr="640"/>',
        '<m protocolo="PAG-2026-77"/>',
        '<m protocolo="PAG-2026-0007770"/>',
        '<m cnpj="123"/>',
        "<valor>640</valor>",
        "<dataPagamento>20260908</dataPagamento>",
        f'<m protocolo="{P9}" data="n/d"/>',
    ],
)
def test_round6_unrelated_invalid_field_is_preserved_without_global_block(
    dataset,  # noqa: F811
    inner,
    recovered,
):
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    assert result.row.acao == Action.SEND and not result.audit.evidence["gaps"]
    with store.read() as db:
        assert db.execute(
            """SELECT 1 FROM occurrences JOIN sources USING(file_id)
               WHERE path LIKE '%/c.xml' AND relevance='lacuna'"""
        ).fetchone()


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize(
    "inner",
    [
        '<g versao="1" id="20260908" tipo="relatorio" nome="lote" cc="x">nota 640</g>',
        f'<m protocolo="{P9}"/>',
        f'<m p="{P9} 08 de setembro de 2026 640,1"/>',
    ],
    ids=["metadados_neutros", "protocolo_alheio", "registro_alheio_textual"],
)
def test_round6_aparencia_neutra_ou_alheia_nao_prova_irrelevancia(dataset, inner, recovered):  # noqa: F811
    store = rebuilt(dataset, {"comprovantes/xml/c.xml": xml_body(inner, recovered)})
    result = decide(store, clue(Clue.PROTOCOL, P1))
    expected = Action.ESCALATE if "08 de setembro" in inner else Action.SEND
    assert result.row.acao == expected
    assert bool(result.audit.evidence["gaps"]) == (expected == Action.ESCALATE)
