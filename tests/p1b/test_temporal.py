from datetime import date, datetime, timedelta

import pytest

from olx_finance.agent.temporal import date_precision, parse_money, resolve_date

# Quarta-feira 2 de dezembro de 2026, 12h em São Paulo.
from olx_finance.contracts.request import SAO_PAULO
from olx_finance.data.query import date_range

REF = datetime(2026, 12, 2, 12, tzinfo=SAO_PAULO)


@pytest.mark.parametrize(
    "literal,start,end",
    [
        ("semana passada", date(2026, 11, 23), date(2026, 11, 29)),
        ("mês passado", date(2026, 11, 1), date(2026, 11, 30)),
        ("ontem", date(2026, 12, 1), date(2026, 12, 1)),
        ("11/09", date(2026, 9, 11), date(2026, 9, 11)),
        ("15/12", date(2025, 12, 15), date(2025, 12, 15)),  # ano ausente: contexto do pedido
        ("11/09/2025", date(2025, 9, 11), date(2025, 9, 11)),
        ("5 de março", date(2026, 3, 5), date(2026, 3, 5)),
        ("março", date(2026, 3, 1), date(2026, 3, 31)),
        ("mês de dezembro", date(2026, 12, 1), date(2026, 12, 31)),
        ("2026-10-07", date(2026, 10, 7), date(2026, 10, 7)),
    ],
)
def test_relative_and_partial_dates(literal, start, end):
    window = resolve_date(literal, REF)
    assert (window.start, window.end) == (start, end)


@pytest.mark.parametrize(
    "literal", ["31/02", "99/99/2026", "13/2026", "00/2026", "02/0000", "09/2026.", "alguma data"]
)
def test_unresolvable_dates_are_none_not_guessed(literal):
    assert resolve_date(literal, REF) is None


@pytest.mark.parametrize(
    "literal,start,end",
    [
        ("02/2024", date(2024, 2, 1), date(2024, 2, 29)),
        ("2/2027", date(2027, 2, 1), date(2027, 2, 28)),
        ("12/2026", date(2026, 12, 1), date(2026, 12, 31)),
    ],
)
def test_numeric_month_matches_retrieval_and_includes_both_limits(literal, start, end):
    retrieval = date_range(literal, REF.date())
    verification = resolve_date(literal, REF)
    assert (
        (retrieval.lower, retrieval.upper) == (verification.start, verification.end) == (start, end)
    )
    assert verification.contains(start) and verification.contains(end)
    assert not verification.contains(start - timedelta(days=1))
    assert not verification.contains(end + timedelta(days=1))


def test_week_near_year_boundary_uses_local_calendar():
    ref = datetime(2027, 1, 1, 1, tzinfo=SAO_PAULO)  # sexta-feira
    window = resolve_date("semana passada", ref)
    assert (window.start, window.end) == (date(2026, 12, 21), date(2026, 12, 27))


def test_precision_classification():
    assert date_precision("11/09") == "parcial"
    assert date_precision("09/2026") == "parcial"
    assert date_precision("11/09/2026") == "exata"
    assert date_precision("semana passada") == "relativa"
    assert date_precision("março") == "relativa"


@pytest.mark.parametrize(
    "literal,approximate,cents,tolerance",
    [
        ("R$ 91,27", False, 9127, 0),
        ("R$ 1.234,56", False, 123456, 0),
        ("R$ 640,10", False, 64010, 0),
        ("15,4 mil", False, 1_540_000, 5000),  # ±R$ 50 (IDP-04)
        ("20 mil", False, 2_000_000, 50_000),
        ("R$ 1.500", True, 150_000, 5000),
    ],
)
def test_money_is_exact_integer_cents(literal, approximate, cents, tolerance):
    money = parse_money(literal, approximate=approximate)
    assert (money.cents, money.tolerance_cents) == (cents, tolerance)


def test_money_rejects_non_numeric():
    assert parse_money("muito dinheiro") is None
