import json
import sqlite3
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from evaluation.finance_data import inventory, measure
from olx_finance.contracts.interpretation import (
    Clue,
    Intent,
    InterpretedRequest,
    Mention,
    MentionStatus,
    Precision,
)
from olx_finance.contracts.request import Channel, IdentityStatus, Request, RequesterContext
from olx_finance.contracts.retrieval import CoverageStatus, IssueKind, Quality, SourceState
from olx_finance.contracts.tools import GapArgs, OccurrenceArgs, PaymentSearchArgs, SupplierArgs
from olx_finance.data.parsers import txt, xml
from olx_finance.data.query import Range, amount_range, date_range
from olx_finance.data.requests import csv_requests, eml_request, slack_requests
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.data.store import FinancialStore, build
from olx_finance.data.tools import BoundFinancialTools
from olx_finance.data.workbook import excel

TAX = "99000000900010"
TAX_OTHER = "99000000900011"
P1 = "PAG-2026-000001"
P2 = "PAG-2026-000002"
P3 = "PAG-2026-000003"
REFERENCE = datetime(2026, 9, 14, 1, tzinfo=UTC)
HEADER = "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via"
CENTER = "CC-TI-01"


def workbook(*tabs):
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in tabs:
        sheet = wb.create_sheet(title)
        for row in rows:
            sheet.append(row)
    data = BytesIO()
    wb.save(data)
    return data.getvalue()


def v1(protocol=P1, *, amount="-640.10", tax=TAX, center=CENTER, name="Aurora Píxel"):
    return (
        f"<pagamento><protocolo>{protocol}</protocolo><dataPagamento>2026-09-08</dataPagamento>"
        f"<valor>{amount}</valor><favorecido><nome>{name}</nome><cnpj>{tax}</cnpj></favorecido>"
        f"<centroCusto>{center}</centroCusto></pagamento>"
    )


def line(
    protocol=P1, *, amount="-640,10", date="08/09/2026", name="Aurora Píxel", tax=TAX, cc=CENTER
):
    return f'{protocol};{date};{amount};"{name}";{tax};{cc};PIX;conta-sintetica;1'


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / "origens"
    for kind in ("xml", "txt", "excel"):
        (root / "comprovantes" / kind).mkdir(parents=True)
    (root / "centros_de_custo.xlsx").write_bytes(
        workbook(
            (
                "Centros",
                [("Centro de custo", "Área dona"), (CENTER, "Tecnologia"), ("CC-RH-02", "RH")],
            ),
            (
                "Fornecedores",
                [
                    ("CNPJ", "Razão Social", "Centro de Custo Padrão", "Nome Fantasia"),
                    (TAX, "Aurora Píxel", CENTER, "Aurora Loja"),
                    (TAX_OTHER, "Bosque Lunar", "CC-RH-02", None),
                ],
            ),
            (
                "Solicitantes",
                [
                    ("ID Solicitante", "E-mail", "ID Slack", "Área"),
                    ("req-1", "um@example.test", "U123", "Tecnologia"),
                    ("req-2", "dois@example.test", "U456", "RH"),
                    ("req-3", "conflito@example.test", "U456", "Tecnologia"),
                ],
            ),
        )
    )
    fixed = "20260908" + "-000000064010" + TAX + "AURORA PIXEL".ljust(40) + CENTER.ljust(10)
    fixed += P1.replace("-", "").ljust(14) + "PIX" + "2"
    (root / "comprovantes/txt/fixa.txt").write_text(fixed, encoding="utf-8")
    (root / "comprovantes/txt/tabela.txt").write_text(
        HEADER
        + "\n"
        + line("", amount="150,00", date="18/09/2026")
        + "\n"
        + line(P2, amount="150,00", date="18/09/2026", name="Bosque Lunar", tax=TAX_OTHER)
        + "\n"
        + line(P3, amount="12,00", name="Bosque Lunar", tax=TAX_OTHER, cc="CC-ZZZ-88"),
        encoding="utf-8",
    )
    (root / "comprovantes/xml/misto.xml").write_text(
        f'<lote>{v1()}<Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10" via="2" '
        f'emitido="2026-09-09"><Fav nome="Aurora Píxel" cnpj="{TAX}"/><CC>{CENTER}</CC>'
        "</Registro></lote>",
        encoding="utf-8",
    )
    (root / "comprovantes/excel/lote.xlsx").write_bytes(
        workbook(
            (
                "Folha A",
                [
                    ("Valor", "Data de pagamento", "Protocolo", "CNPJ", "Fornecedor", "Via"),
                    (150.00, date(2026, 9, 18), P2, TAX_OTHER, "Bosque Lunar", 1),
                ],
            ),
        )
    )
    return root, tmp_path / "financeiro.db"


@pytest.fixture
def store(dataset):
    root, destination = dataset
    build(root, destination)
    return FinancialStore(destination)


def search(*items, requester=None):
    mentions = tuple(
        Mention(field=field, literal=literal, evidence=literal, precision=precision, status=status)
        for field, literal, precision, status in items
    )
    text = " / ".join(item.literal for item in mentions)
    request = Request(
        request_id="sintetico",
        text=text,
        requester=requester
        or RequesterContext(
            channel=Channel.CSV,
            sender_id=None,
            reference_at=REFERENCE,
            identity_status=IdentityStatus.UNKNOWN,
        ),
    )
    interpretation = InterpretedRequest(
        intent=Intent.RECEIPT,
        absent=tuple(field for field in Clue if field not in {item.field for item in mentions}),
        mentions=mentions,
        ambiguities=(),
    )
    return request, interpretation


def clue(field, literal, precision=Precision.EXACT, status=MentionStatus.AFFIRMED):
    return field, literal, precision, status


def coverage(result, name):
    return next(item for item in result.coverage if item.query == name)


def rewrite_archive(data, transform):
    out = BytesIO()
    with ZipFile(BytesIO(data)) as src, ZipFile(out, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, transform(item.filename, src.read(item)))
    return out.getvalue()


def test_snapshot_idempotent_readonly_and_physical_occurrences(dataset, store):
    root, destination = dataset
    original = destination.read_bytes()
    assert build(root, destination) == store.snapshot()
    assert destination.read_bytes() == original
    result = SQLiteRetrieval(store).retrieve(
        *search(clue(Clue.PROTOCOL, P1), clue(Clue.AMOUNT, "-640,10"))
    )
    assert [candidate.protocol for candidate in result.candidates] == [P1]
    records = result.candidates[0].occurrences
    assert len(records) == 3
    assert len({item.occurrence_id for item in records}) == 3
    assert {item.amount_cents.value for item in records} == {-64010}
    assert {item.copy_number.value for item in records} == {1, 2}
    assert {item.amount_cents.original for item in records} == {"-640.10", "-000000064010"}
    assert all(
        store.origin_path(item.source.file_id).startswith("comprovantes/") for item in records
    )
    assert not any(item.kind == IssueKind.MATERIAL_CONFLICT for item in result.issues)
    assert coverage(result, "lacunas").issue_ids == ()
    with store.read() as db, pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.execute("DELETE FROM occurrences")
    assert inventory(store)["pagamentos_logicos"] == 3
    assert not Path(str(destination) + "-wal").exists()
    (root / "comprovantes/txt/novo.txt").write_text("quebrado")
    with pytest.raises(ValueError, match="outro_snapshot"):
        build(root, destination)
    assert destination.read_bytes() == original
    assert not list(destination.parent.glob(".financeiro-*"))


def test_xml_recovery_lexical_context_and_unknown_tail():
    source = (
        "<lote><!-- fake "
        + v1(P2)
        + " -->"
        + v1(P1)
        + "<![CDATA["
        + v1(P2)
        + "]]>"
        + '<Registro protocolo="'
        + P3
        + '"><Fav>'
        + v1(P2)
    )
    records = list(xml(source.encode()))
    recovered = [item for item in records if item.state == "recovered"]
    assert [item.fields["protocol"] for item in recovered] == [P1]
    assert any(item.state == "truncated" for item in records)
    assert any(item.reason == "texto_nao_segmentado" for item in records)
    with pytest.raises(ValueError, match="dtd"):
        list(
            xml(
                f'<!DOCTYPE lote [<!ENTITY x SYSTEM "file:///sintetico">]><lote>{v1()}</lote>'.encode()
            )
        )
    assert all(
        item.state != "recovered" for item in xml(f'<lote xmlns="urn:sintetico">{v1()}'.encode())
    )
    assert all(item.state != "recovered" for item in xml(f"<lote><!-- {v1()}".encode()))


def test_txt_encodings_quote_rules_and_displacement():
    data = (
        HEADER
        + "\n"
        + line(name="Café; Oficina")
        + "\n"
        + line(P2, name="duas\nlinhas")
        + "\nregistro;deslocado"
    ).encode("latin-1")
    records = list(txt(data))
    assert records[0].fields["name"] == "Café; Oficina"
    assert records[1].position == "linhas:3-4"
    assert records[2].reason == "colunas_deslocadas"
    vertical = f"2026-09-08|Aurora|{TAX}|-640.10|PIX|{CENTER}|{P1}|2|conta"
    assert list(txt(vertical.encode()))[0].fields["protocol"] == P1
    with pytest.raises(ValueError, match="ambigua"):
        list(txt(data + b"\x80"))
    assert list(txt(data + b"\x80", encoding="cp1252"))[0].layout.endswith("cp1252")


def test_excel_header_dimension_numeric_formula_external_links():
    data = workbook(
        (
            "Histórico",
            [
                ("texto sem escopo",),
                (None, "CNPJ", "Data", "Valor", "Protocolo", "Via"),
                (None, TAX, date(2026, 9, 8), "=100+1", P1, 2),
            ],
        ),
        ("Nova", [("valor", "data", "protocolo"), (-640.10, "08/09/2026", P2)]),
    )
    data = rewrite_archive(
        data,
        lambda path, contents: (
            contents.replace(b'<dimension ref="A1:F3"', b'<dimension ref="A1:A1"')
            if path.endswith("sheet1.xml")
            else contents
        ),
    )
    records = list(excel(data))
    assert records[0].reason == "linha_antes_do_cabecalho"
    assert records[1].position == "aba:Histórico/linha:3"
    assert records[1].fields["amount"] == "=100+1"
    assert records[2].fields["amount"] == "-640.1"
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr("../fake", "teste")
    with pytest.raises(ValueError, match="inseguro"):
        list(excel(out.getvalue()))


def test_unknown_gap_and_compatible_orphan_never_become_false_uniqueness(dataset):
    root, destination = dataset
    (root / "comprovantes/xml/filhos.xml").write_text(f"<lote>{v1(P3, amount='30.00')}<Registro")
    (root / "comprovantes/txt/compativel.txt").write_text(
        HEADER
        + "\n"
        + line("", amount="150,00", date="18/09/2026", name="Bosque Lunar", tax=TAX_OTHER),
        encoding="utf-8",
    )
    build(root, destination)
    store = FinancialStore(destination)
    retrieval = SQLiteRetrieval(store)
    result = retrieval.retrieve(*search(clue(Clue.PROTOCOL, P2), clue(Clue.AMOUNT, "150,00")))
    # A dupla data/valor mantém o auxiliar em escopo, mesmo com CNPJ divergente.
    orphans = [candidate for candidate in result.candidates if candidate.protocol is None]
    assert len(orphans) == 2
    assert {item.occurrences[0].supplier_id.value for item in orphans} == {TAX, TAX_OTHER}
    orphan = next(item for item in orphans if item.occurrences[0].supplier_id.value == TAX_OTHER)
    assert orphan.occurrences[0].supplier_id.value == TAX_OTHER
    assert orphan.occurrences[0].protocol.quality == Quality.ORIGINAL_EMPTY
    assert orphan.occurrences[0].source.state == SourceState.QUARANTINED
    assert {item.protocol for item in result.candidates} == {None, P2}
    selected = set(coverage(result, "lacunas").issue_ids)
    assert any(
        item.kind == IssueKind.INVALID_FIELD
        and item.issue_id in selected
        and "protocol" in item.affected_fields
        for item in result.issues
    )
    with store.read() as db:
        assert db.execute(
            """SELECT 1 FROM occurrences o JOIN sources s USING(file_id)
               WHERE s.path LIKE '%filhos.xml' AND o.parsing='truncated'"""
        ).fetchone()  # a cauda permanece inventariada, mesmo sem indício deste pedido
    p3 = retrieval.retrieve(*search(clue(Clue.PROTOCOL, P3)))
    conflict = next(item for item in p3.issues if item.kind == IssueKind.MATERIAL_CONFLICT)
    assert set(conflict.affected_fields) == {"supplier_id", "amount_cents"}
    assert len(p3.candidates[0].occurrences) == 2 or any(
        len(c.occurrences) == 2 for c in p3.candidates
    )


def test_fuzzy_not_exact_value_broadening_and_no_first_result(store):
    retrieval = SQLiteRetrieval(store)
    result = retrieval.retrieve(
        *search(clue(Clue.SUPPLIER, "Auroa Pixel"), clue(Clue.AMOUNT, "-640,10"))
    )
    assert coverage(result, "aproximada").candidate_count == 1
    assert [item.protocol for item in result.candidates] == [P1]
    result = retrieval.retrieve(*search(clue(Clue.AMOUNT, "-640,11")))
    assert result.candidates == ()
    assert coverage(result, "estruturada").status == CoverageStatus.EXECUTED
    result = retrieval.retrieve(
        *search(
            clue(Clue.PROTOCOL, P1, status=MentionStatus.CORRECTED),
            clue(Clue.PROTOCOL, P2, status=MentionStatus.ALTERNATIVE),
            clue(Clue.PROTOCOL, P3, status=MentionStatus.ALTERNATIVE),
            clue(Clue.PROTOCOL, "PAG-2026-999999", status=MentionStatus.NEGATED),
        )
    )
    assert {item.protocol for item in result.candidates if item.protocol} == {P2, P3}
    assert coverage(result, "protocolo_exato").candidate_count == 2
    assert "PAG-2026-999999" not in {
        item.value for item in coverage(result, "protocolo_exato").parameters
    }


def test_date_precision_other_and_invalid_coverage(store):
    assert date_range(
        "semana passada",
        REFERENCE.astimezone(
            RequesterContext(
                channel=Channel.CSV,
                sender_id=None,
                reference_at=REFERENCE,
                identity_status=IdentityStatus.UNKNOWN,
            ).local_reference_at.tzinfo
        ).date(),
    ) == Range(date(2026, 8, 31), date(2026, 9, 6))
    assert date_range("fevereiro", date(2028, 6, 1)) == Range(date(2028, 2, 1), date(2028, 2, 29))
    assert date_range("8/9", date(2027, 1, 1)) == Range(date(2026, 9, 8), date(2026, 9, 8))
    assert amount_range("15,4 mil", Precision.APPROXIMATE) == Range(1535000, 1545000)
    retrieval = SQLiteRetrieval(store)
    result = retrieval.retrieve(*search(clue(Clue.DATE, "algum dia próximo", Precision.RELATIVE)))
    assert any(item.status == CoverageStatus.PENDING for item in result.coverage)
    assert coverage(result, "estruturada").candidate_count is None
    request, interpretation = search(clue(Clue.PROTOCOL, P1))
    other = retrieval.retrieve(request, interpretation.model_copy(update={"intent": Intent.OTHER}))
    assert not other.candidates and all(
        item.status == CoverageStatus.NOT_APPLICABLE for item in other.coverage
    )
    with pytest.raises(ValueError, match="evidência"):
        retrieval.retrieve(
            request.model_copy(update={"text": "texto desconectado"}), interpretation
        )


def test_failure_is_not_zero_matches(store):
    request, interpretation = search(clue(Clue.PROTOCOL, P1))
    with store.read() as db:

        def deny(action, table, *_):
            if action == sqlite3.SQLITE_READ and table == "occurrences":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(deny)
        result = SQLiteRetrieval.retrieve_in_snapshot(db, request, interpretation)
    assert coverage(result, "protocolo_exato").status == CoverageStatus.FAILED
    assert coverage(result, "protocolo_exato").candidate_count is None
    assert any(item.kind == IssueKind.LOOKUP_FAILURE for item in result.issues)


def test_catalog_and_channels(store):
    assert store.center_departments(CENTER) == ("tecnologia",)
    assert store.supplier_defaults(TAX)[0][1] == CENTER
    found = next(
        csv_requests(
            b"id_pedido,email,timestamp,texto\nx,UM@example.test,"
            b'2026-09-14T01:00:00+00:00,"preserve  espacos"',
            store,
        )
    )
    assert found.requester.requester_id == "req-1"
    assert found.text == "preserve  espacos"
    item = next(
        slack_requests(
            json.dumps(
                [
                    {"user": "U456", "text": "Eu sou do RH", "ts": "1710000000.123456"},
                ]
            ).encode(),
            store,
        )
    )
    assert item.requester.identity_status == IdentityStatus.CONFLICTING
    message = eml_request(
        b"From: U <um@example.test>\r\nDate: Mon, 14 Sep 2026 01:00:00 +0000\r\n"
        b"To: rh@example.test\r\n\r\nDigo que sou do RH.\r\n",
        "e-1.eml",
        store,
    )
    assert message.requester.department_id == "tecnologia"
    assert message.request_id == "e-1"
    naive = next(
        csv_requests(b"id,email,timestamp,texto\nx,um@example.test,2026-09-14T01:00:00,x", store)
    )
    assert naive.requester.reference_at.isoformat() == "2026-09-14T01:00:00-03:00"


@pytest.fixture
def store_with_tail(dataset):
    """Acrescenta um trecho truncado com o protocolo P1: sem escopo exclusivo, relevante a P1."""
    root, destination = dataset
    (root / "comprovantes/xml/cauda.xml").write_text(
        f'<lote><Registro protocolo="{P1}" data="2026-09-08"', encoding="utf-8"
    )
    build(root, destination)
    return FinancialStore(destination)


def test_financial_tools_context_and_references(store_with_tail):
    store = store_with_tail
    requester = store.requester(Channel.CSV, "um@example.test", REFERENCE)
    request, interpretation = search(
        clue(Clue.SUPPLIER, "Aurora Loja"), clue(Clue.PROTOCOL, P1), requester=requester
    )
    retrieval = SQLiteRetrieval(store)
    result = retrieval.retrieve(request, interpretation)
    backend = BoundFinancialTools(retrieval, request, interpretation, result)
    supplier = backend.resolver_fornecedor(
        SupplierArgs(mention="Aurora Loja"), backend.context()
    ).suppliers[0]
    ref = backend.candidate_reference(
        next(item for item in result.candidates if item.protocol == P1)
    )
    gap = backend.gap_reference(coverage(result, "lacunas"))
    context = backend.context((supplier.evidence_ref, ref, gap))
    found = backend.buscar_pagamentos(
        PaymentSearchArgs(protocol=P1, supplier_ref=supplier.evidence_ref), context
    )
    # Data e valor de P1 não foram critérios do pedido: o fornecedor coincidente
    # continua uma hipótese interna, separada do protocolo e da projeção autorizada.
    assert {item.protocol for item in found.candidates} == {P1, None}
    assert found.coverage[0].required is False
    assert (
        len(backend.consultar_ocorrencias(OccurrenceArgs(candidate_ref=ref), context).occurrences)
        == 3
    )
    assert backend.consultar_lacunas(GapArgs(hypothesis_ref=gap), context).issues
    with pytest.raises(ValueError, match="referencia"):
        backend.consultar_ocorrencias(OccurrenceArgs(candidate_ref=ref), backend.context())
    with pytest.raises(ValueError, match="contexto"):
        backend.resolver_fornecedor(
            SupplierArgs(mention="Aurora Loja"), context.model_copy(update={"request_id": "outro"})
        )
    with pytest.raises(ValueError, match="evidencia"):
        backend.buscar_pagamentos(PaymentSearchArgs(protocol=P2), context)


def test_minimized_false_ambiguity_measure(store_with_tail):
    store = store_with_tail
    cases = [
        search(clue(Clue.PROTOCOL, P1), clue(Clue.AMOUNT, "-640,10")),
        search(clue(Clue.PROTOCOL, P2), clue(Clue.AMOUNT, "150,00")),
    ]
    metrics = measure(store, cases)
    # A cauda com pista de P1 e o auxiliar compatível com P2 são consultados separadamente.
    assert metrics["pedidos_com_lacuna_relevante"] == 2
    # O campo inválido de outro protocolo fica fora das duas consultas pertinentes.
    assert metrics["pedidos_em_que_escopo_excluiu_lacunas"] == 2
    # O auxiliar de P2 continua no escopo pela dupla data/valor, apesar do CNPJ.
    assert metrics["lacunas_excluidas_por_pedido_somadas"] == 4
    assert "Aurora" not in json.dumps(metrics)


def test_field_quality_is_preserved_without_inventing_defaults(dataset):
    root, destination = dataset
    xml_path = root / "comprovantes/xml/qualidade.xml"
    xml_path.write_text(
        f'<lote><Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10"><Fav cnpj="{TAX}" />'
        f'</Registro><Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10"><CC/>'
        f'</Registro><Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10">'
        f"<CC>{CENTER}</CC><CC>CC-RH-02</CC></Registro></lote>"
    )
    build(root, destination)
    result = SQLiteRetrieval(FinancialStore(destination)).retrieve(
        *search(clue(Clue.PROTOCOL, P1), clue(Clue.AMOUNT, "-640,10"))
    )
    primary = next(candidate for candidate in result.candidates if candidate.protocol == P1)
    assert {item.cost_center.quality for item in primary.occurrences} == {
        Quality.PRESENT,
        Quality.PARSE_FAILED,
        Quality.ORIGINAL_ABSENT,
        Quality.ORIGINAL_EMPTY,
    }
    assert all(
        item.cost_center.value is None
        for item in primary.occurrences
        if item.cost_center.quality != Quality.PRESENT
    )


def test_exact_cnpj_conflicts_with_name_without_hiding_cnpj_evidence(store):
    result = SQLiteRetrieval(store).retrieve(
        *search(
            clue(Clue.TAX_ID, TAX),
            clue(Clue.SUPPLIER, "Bosque Lunar"),
            clue(Clue.AMOUNT, "-640,10"),
        )
    )
    assert coverage(result, "cnpj_com_demais_indicios").candidate_count == 1
    assert coverage(result, "estruturada").candidate_count == 0
    assert [candidate.protocol for candidate in result.candidates] == [P1]


def test_recovery_has_no_top_k_and_retains_collision(dataset):
    root, destination = dataset
    (root / "comprovantes/txt/coorte.txt").write_text(
        HEADER + "\n" + "\n".join(line(f"PAG-2026-{100 + i:06d}", tax=TAX_OTHER) for i in range(25))
    )
    build(root, destination)
    result = SQLiteRetrieval(FinancialStore(destination)).retrieve(
        *search(clue(Clue.SUPPLIER, "Aurora Pixel"), clue(Clue.AMOUNT, "-640,10"))
    )
    assert coverage(result, "estruturada").candidate_count == 26
    assert len(result.candidates) == 26
    assert {
        item.supplier_id.value for candidate in result.candidates for item in candidate.occurrences
    } == {
        TAX,
        TAX_OTHER,
    }


def test_missing_origin_and_xlsx_raw_date_source(dataset):
    root, destination = dataset
    (root / "comprovantes/xml/misto.xml").unlink()
    build(root, destination)
    store = FinancialStore(destination)
    result = SQLiteRetrieval(store).retrieve(*search(clue(Clue.PROTOCOL, P2)))
    assert any(issue.kind == IssueKind.SOURCE_UNAVAILABLE for issue in result.issues)
    primary = next(candidate for candidate in result.candidates if candidate.protocol == P2)
    xlsx = next(
        item
        for item in primary.occurrences
        if store.occurrence_metadata(item.occurrence_id)["layout"] == "xlsx"
    )
    assert xlsx.payment_date.value == date(2026, 9, 18)
    assert xlsx.payment_date.original.isdigit()
    with store.read() as db:
        assert db.execute("SELECT count(*) FROM quarantine").fetchone() == (1,)
    with pytest.raises(ValueError, match="duplicados"):
        list(slack_requests(b'[{"user":"U456","user":"U123","ts":"1.2","text":"texto"}]', store))
