"""Regressões de leitura: relatório da Tesouraria, serial Excel, float e CNPJ tipográfico."""

import pytest

from olx_finance.data import normalize as norm
from olx_finance.data.normalize import ExcelNumber
from olx_finance.data.workbook import excel
from tests.test_finance_data import CENTER, P1, P2, TAX, workbook

TREASURY = (
    "ID",
    "Dt. Pagamento",
    "Valor (R$)",
    "Fornecedor",
    "CNPJ/CPF",
    "C. Custo",
    "Meio de pagamento",
    "Dados bancários",
    "Emissão",
)


def test_treasury_report_header_is_recognized():
    data = workbook(
        (
            "Abr-26",
            [
                ("Relatório de pagamentos - abril/2026",),
                ("Gerado pela Tesouraria",),
                TREASURY,
                (
                    P1,
                    46132,
                    9375.790000000001,
                    "Aurora Píxel",
                    TAX,
                    CENTER,
                    "PIX",
                    "1/2/3",
                    "1ª via",
                ),
                (
                    P2,
                    "21/04/2026",
                    "R$ 1.085,09",
                    "Aurora Píxel",
                    TAX,
                    CENTER,
                    "TED",
                    "1/2",
                    "2ª via",
                ),
                ("TOTAL", None, 10460.88, None, None, None, None, None, "TOTAL"),
            ],
        )
    )
    records = {r.position: r for r in excel(data)}
    first = records["aba:Abr-26/linha:4"]
    assert first.fields["protocol"] == P1
    assert first.fields["tax_id"] == TAX
    assert first.fields["center"] == CENTER
    assert first.fields["copy"] == "1ª via"
    assert str(first.fields["date"]) == "2026-04-20"  # serial sem formato de data
    assert norm.amount(first.fields["amount"]) == 937579  # resíduo binário do float
    assert "issued_at" not in first.fields
    assert records["aba:Abr-26/linha:5"].fields["copy"] == "2ª via"


def test_issue_date_column_with_dates_stays_issue_date():
    header = ("Protocolo", "Data", "Valor", "Favorecido", "CNPJ", "Emissão")
    data = workbook(("Set", [header, (P1, "08/09/2026", "640,10", "Aurora", TAX, "09/09/2026")]))
    (record,) = list(excel(data))
    assert record.fields["issued_at"] == "09/09/2026"
    assert "copy" not in record.fields


def test_excel_float_artifact_rounds_but_real_fraction_is_rejected():
    assert norm.amount(ExcelNumber("9375.790000000001")) == 937579
    assert norm.amount(ExcelNumber("1085.0899999999999")) == 108509
    with pytest.raises(ValueError):
        norm.amount(ExcelNumber("10.005"))


@pytest.mark.parametrize(
    ("original", "expected"),
    [("99.301.128/ 0001-00", "99301128000100"), ("99.3O1.212/0001-00", "99301212000100")],
)
def test_typographic_tax_id_repair(original, expected):
    assert norm.repaired_tax_id(original) == expected


@pytest.mark.parametrize("original", ["99.301.492/0001-0", "9930012300010", "99.301.212/0001-00"])
def test_tax_id_repair_never_infers_digits(original):
    with pytest.raises(ValueError):
        norm.repaired_tax_id(original)
