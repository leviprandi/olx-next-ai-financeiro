"""Representações verificáveis compartilhadas pelos adaptadores e pela busca."""

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from olx_finance.contracts.retrieval import FieldFact, Quality

PROTO = re.compile(r"PAG[- ]?([0-9]{4})[- ]?([0-9]{6})", re.ASCII | re.I)
CENTER = re.compile(r"CC[ -]?([A-Z]{2,12})[ -]?([0-9]{2})", re.ASCII | re.I)
TAX = re.compile(r"(?:[0-9]{14}|[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2})")
MONEY = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2})")
MAX_INT = 2**63 - 1


def name(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def protocol(value: str) -> str:
    if match := PROTO.fullmatch(value.strip()):
        return f"PAG-{match[1]}-{match[2]}"
    raise ValueError("protocolo")


def center(value: str) -> str:
    if match := CENTER.fullmatch(value.strip()):
        return f"CC-{match[1].upper()}-{match[2]}"
    raise ValueError("centro")


def tax_id(value: str) -> str:
    value = value.strip()
    if TAX.fullmatch(value):
        return re.sub(r"\D", "", value)
    raise ValueError("cnpj")


def payment_date(value: str) -> date:
    s = value.strip()
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        return date.fromisoformat(s)
    if re.fullmatch(r"[0-9]{8}", s):
        return datetime.strptime(s, "%Y%m%d").date()
    if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", s):
        return datetime.strptime(s, "%d/%m/%Y").date()
    if m := re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]00:00:00(?:\.0+)?", s):
        return date.fromisoformat(m[1])
    raise ValueError("data")


def decimal_cents(value: Decimal) -> int:
    if not value.is_finite() or value.adjusted() > 16 or value.adjusted() < -2 and value:
        raise ValueError("limite monetário")
    if not value:
        return 0
    numerator, denominator = value.as_integer_ratio()
    cents, remainder = divmod(numerator * 100, denominator)
    if remainder or not -MAX_INT <= cents <= MAX_INT:
        raise ValueError("precisão monetária")
    return cents


def amount(value: str) -> int:
    if isinstance(value, ExcelNumber):
        if len(value) > 40:
            raise ValueError("valor")
        try:
            return decimal_cents(Decimal(value))
        except InvalidOperation:
            raise ValueError("valor") from None
    s = value.strip().removeprefix("R$").strip()
    if len(s) > 40 or not MONEY.fullmatch(s):
        raise ValueError("valor")
    return decimal_cents(Decimal(s.replace(".", "").replace(",", ".") if "," in s else s))


def fixed_amount(value: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+", value.strip()):
        raise ValueError("centavos")
    return int(value)


def copy_number(value: str) -> int:
    if value.strip() in ("1", "2"):
        return int(value)
    raise ValueError("via")


class Unreadable(str):
    """Valor fisicamente registrado, mas que não constitui um fato."""


class ExcelNumber(str):
    """Representação decimal original do XML interno do XLSX."""


class Observed(str):
    def __new__(cls, value: str, original: str):
        item = super().__new__(cls, value)
        item.original = original
        return item


def fact(kind, raw: str | None, convert, transformation: str, *, missing=Quality.ORIGINAL_ABSENT):
    if isinstance(raw, Unreadable):
        return FieldFact[kind](quality=Quality.PARSE_FAILED, original=str(raw))
    if raw is None:
        return FieldFact[kind](quality=missing)
    original = getattr(raw, "original", str(raw))
    if not raw.strip():
        return FieldFact[kind](quality=Quality.ORIGINAL_EMPTY, original=original)
    try:
        value = convert(raw)
        if value == "":
            raise ValueError("vazio")
        return FieldFact[kind](
            quality=Quality.PRESENT, original=original, value=value, transformation=transformation
        )
    except ValueError:
        return FieldFact[kind](quality=Quality.INVALID, original=original)
