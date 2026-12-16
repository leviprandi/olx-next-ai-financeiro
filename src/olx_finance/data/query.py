"""Conversão determinística de menções literais em hipóteses de busca."""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from olx_finance.contracts.interpretation import Clue, Precision

from . import normalize as norm

MONTHS = (
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro"
).split()
COLUMNS = {
    Clue.PROTOCOL: "protocol",
    Clue.SUPPLIER: "supplier_name",
    Clue.TAX_ID: "supplier_id",
    Clue.DATE: "payment_date",
    Clue.AMOUNT: "amount_cents",
    Clue.COST_CENTER: "cost_center",
}


@dataclass(frozen=True)
class Range:
    lower: date | int
    upper: date | int
    signed: bool = False


def month_range(year: int, month: int) -> Range:
    return Range(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


def numeric_month_range(text: str) -> Range | None:
    """Retorna o mês civil de uma menção MM/AAAA, com o ano explícito."""
    if match := re.fullmatch(r"(\d{1,2})/(\d{4})", text):
        return month_range(int(match[2]), int(match[1]))
    return None


def contextual_civil_date(month: int, day: int, reference: date) -> date:
    """Dia/mês sem ano segue o contexto de um comprovante de pagamento passado."""
    candidate = date(reference.year, month, day)
    if candidate > reference:
        return candidate.replace(year=reference.year - 1)
    return candidate


def date_range(literal: str, reference: date) -> Range:
    text = literal.strip()
    plain = norm.name(text)
    if plain in ("semana passada", "na semana passada", "a semana passada", "semana anterior"):
        monday = reference - timedelta(days=reference.weekday() + 7)
        return Range(monday, monday + timedelta(days=6))
    if plain in ("nessa semana", "nesta semana", "essa semana", "esta semana"):
        monday = reference - timedelta(days=reference.weekday())
        return Range(monday, monday + timedelta(days=6))
    if plain in ("neste mes", "nesse mes", "este mes", "esse mes"):
        return month_range(reference.year, reference.month)
    if plain in ("mes passado", "no mes passado", "o mes passado", "mes anterior"):
        last = reference.replace(day=1) - timedelta(days=1)
        return month_range(last.year, last.month)
    relative = {"hoje": 0, "ontem": 1, "anteontem": 2}
    if plain in relative:
        day = reference - timedelta(days=relative[plain])
        return Range(day, day)
    if match := re.fullmatch(r"(\d{1,2})/(\d{1,2})", text):
        day = contextual_civil_date(int(match[2]), int(match[1]), reference)
        return Range(day, day)
    if window := numeric_month_range(text):
        return window
    if match := re.fullmatch(r"(\d{4})-(\d{2})", text):
        return month_range(int(match[1]), int(match[2]))
    if match := re.fullmatch(r"(?:(?:em|mes de) )?(\d{1,2} de )?([a-z]+)(?: de (\d{4}))?", plain):
        if match[2] in MONTHS:
            month = MONTHS.index(match[2]) + 1
            year = int(match[3]) if match[3] else reference.year
            if match[1]:
                number = int(match[1].split()[0])
                day = (
                    date(year, month, number)
                    if match[3]
                    else contextual_civil_date(month, number, reference)
                )
                return Range(day, day)
            if not match[3] and month > reference.month:
                year -= 1
            return month_range(year, month)
    if match := re.fullmatch(r"(?:de |entre )?(.+?)\s+(?:a|ate|até|e)\s+(.+)", text, re.I):
        start = date_range(match[1], reference).lower
        end = date_range(match[2], reference).upper
        if start <= end:
            return Range(start, end)
        raise ValueError("intervalo_invertido")
    day = norm.payment_date(text)
    return Range(day, day)


def amount_range(literal: str, precision: Precision) -> Range:
    text = literal.strip().casefold()
    approximation = re.match(r"(?:cerca de|por volta de|aproximadamente|aprox\.?|~)\s*", text)
    if approximation:
        text = text[approximation.end() :]
    match = re.fullmatch(
        r"(?:r\$\s*)?([-+]?[0-9.,]+)(?:\s*(mil|milhao|milhão|milhoes|milhões))?", text
    )
    if not match or len(match[1]) > 30:
        raise ValueError("valor_mencao")
    number, multiplier = match.groups()
    signed = number.startswith(("+", "-"))
    if multiplier and not re.fullmatch(r"[-+]?\d+(?:[,.]\d{1,6})?", number):
        raise ValueError("valor_mencao")
    if re.fullmatch(r"[-+]?\d{1,3}(?:\.\d{3})+", number) and not multiplier:
        number = number.replace(".", "")
    factor = 1_000 if multiplier == "mil" else 1_000_000 if multiplier else 1
    if multiplier:
        decimal = Decimal(number.replace(",", "."))
        cents = norm.decimal_cents(decimal * factor)
        places = max(0, -decimal.as_tuple().exponent)
    else:
        cents = norm.amount(number)
        fraction = re.search(r"[.,]([0-9]{1,2})$", number)
        places = len(fraction[1]) if fraction else 0
    if precision == Precision.APPROXIMATE or approximation:
        # Meia unidade da última precisão, com limites inteiros arredondados para dentro.
        delta = factor * 50 // 10**places
        return Range(max(-norm.MAX_INT, cents - delta), min(norm.MAX_INT, cents + delta), signed)
    return Range(cents, cents, signed)


def normalize_clue(field: Clue, literal: str, precision: Precision, reference: date):
    if field == Clue.DATE:
        return date_range(literal, reference)
    if field == Clue.AMOUNT:
        return amount_range(literal, precision)
    normalizer = {
        Clue.PROTOCOL: norm.protocol,
        Clue.TAX_ID: norm.tax_id,
        Clue.COST_CENTER: norm.center,
        Clue.SUPPLIER: norm.name,
    }[field]
    value = normalizer(literal)
    if not value:
        raise ValueError("indicio_vazio")
    return value
