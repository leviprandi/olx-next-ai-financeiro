"""Representações verificáveis compartilhadas pelos adaptadores e pela busca."""

import re
import unicodedata
from datetime import date, datetime, timedelta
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


def repaired_tax_id(value: str) -> str:
    """CNPJ com defeito tipográfico demonstrável: espaço interno ou letra O no lugar de zero."""
    candidate = re.sub(r"\s+", "", value).replace("O", "0").replace("o", "0")
    if candidate == value.strip():
        raise ValueError("cnpj")
    return tax_id(candidate)


MONTH_NAMES = {
    name_: number
    for number, names in enumerate(
        (
            ("jan", "janeiro"),
            ("fev", "fevereiro"),
            ("mar", "marco"),
            ("abr", "abril"),
            ("mai", "maio"),
            ("jun", "junho"),
            ("jul", "julho"),
            ("ago", "agosto"),
            ("set", "setembro"),
            ("out", "outubro"),
            ("nov", "novembro"),
            ("dez", "dezembro"),
        ),
        1,
    )
    for name_ in names
}
SEPARATED = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{2}|[0-9]{4})")
TEXTUAL = re.compile(
    r"([0-9]{1,2})(?: de |[ /.-])+([^\W\d_]{3,9})(?: de |[ /.-])+([0-9]{2}|[0-9]{4})", re.I
)
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISO_TIME = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]{1,9})?)?"
)
CENTURY_2000 = 2000


class AmbiguousDate(ValueError):
    """Calendário válido nas duas ordens dia/mês, sob convenção indeterminada."""


def _year(text: str, century: int | None) -> int:
    if len(text) == 4:
        return int(text)
    if century is None:
        raise ValueError("data")
    return century + int(text)


def separated_parts(value: str) -> tuple[int, int] | None:
    """Primeiro e segundo componentes de DD?MM?AA(AA), usados para sinais de convenção."""
    if m := SEPARATED.fullmatch(value.strip()):
        return int(m[1]), int(m[3])
    return None


def payment_date(value: str, *, century: int | None = None, block_ambiguous: bool = False) -> date:
    """Data civil de pagamento. Ano curto exige século explicitamente sustentado pelo layout.

    Instantes com fuso explícito não têm convenção temporal fundamentada e são rejeitados.
    """
    s = value.strip()
    if ISO_DATE.fullmatch(s):
        return date.fromisoformat(s)
    if re.fullmatch(r"[0-9]{8}", s):
        return datetime.strptime(s, "%Y%m%d").date()
    if m := ISO_TIME.fullmatch(s):
        hour, minute, second = int(m[2]), int(m[3]), int(m[4] or 0)
        if hour > 23 or minute > 59 or second > 59:
            raise ValueError("data")
        return date.fromisoformat(m[1])
    if m := SEPARATED.fullmatch(s):
        first, second = int(m[1]), int(m[3])
        if block_ambiguous and first <= 12 and second <= 12 and first != second:
            raise AmbiguousDate("data_ambigua")
        return date(_year(m[4], century), second, first)
    if m := TEXTUAL.fullmatch(s):
        month = MONTH_NAMES.get(name(m[2]))
        if month is None:
            raise ValueError("data")
        return date(_year(m[3], century), month, int(m[1]))
    raise ValueError("data")


def ambiguous_readings(value: str) -> tuple[date, ...]:
    """Datas civis possíveis de DD/MM/AAAA sob convenção dia/mês indeterminada.

    Serve só para refutar: se nenhuma leitura é compatível, a data não confirma o pedido.
    Um ano curto inválido não conserva evidência do século no fato.
    """
    if not (m := SEPARATED.fullmatch(value.strip())) or len(m[4]) != 4:
        return ()
    first, second = int(m[1]), int(m[3])
    year = int(m[4])
    readings = set()
    for day, month in ((first, second), (second, first)):
        try:
            readings.add(date(year, month, day))
        except ValueError:
            continue
    return tuple(sorted(readings))


def serial_date(serial: Decimal, *, epoch_1904: bool) -> date:
    """Data civil de um serial Excel. A fração de dia é descartada sem arredondar."""
    if not serial.is_finite():
        raise ValueError("data")
    day = int(serial.to_integral_value(rounding="ROUND_FLOOR"))
    if epoch_1904:
        if not 0 <= day <= 2957003:
            raise ValueError("data")
        return date(1904, 1, 1) + timedelta(days=day)
    if not 1 <= day <= 2958465 or day == 60:
        raise ValueError("data")
    return date(1899, 12, 31) + timedelta(days=day - (1 if day > 60 else 0))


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
            number = Decimal(value)
        except InvalidOperation:
            raise ValueError("valor") from None
        # O XLSX guarda binário de ponto flutuante: 9375.79 pode chegar como
        # "9375.790000000001". Resíduo abaixo de 1e-6 é artefato de representação.
        if number.is_finite():
            cents = number.quantize(Decimal("0.01"))
            if abs(number - cents) < Decimal("1e-6"):
                number = cents
        return decimal_cents(number)
    s = value.strip().removeprefix("R$").strip()
    if len(s) > 40 or not MONEY.fullmatch(s):
        raise ValueError("valor")
    return decimal_cents(Decimal(s.replace(".", "").replace(",", ".") if "," in s else s))


def fixed_amount(value: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+", value.strip()):
        raise ValueError("centavos")
    return int(value)


COPY_LABEL = re.compile(
    r"([12])\s*[ªa]\s*via|via\s*([12])|(primeira|segunda)\s+via", re.ASCII | re.I
)


def copy_number(value: str) -> int:
    """Via 1 ou 2. Numéricos Excel integralmente equivalentes e rótulos exatos; nada além.

    Sinais, pontuação e qualificadores alteram o significado e invalidam a representação.
    """
    if isinstance(value, ExcelNumber):
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise ValueError("via") from None
        if number.is_finite() and number in (1, 2) and number == number.to_integral_value():
            return int(number)
        raise ValueError("via")
    text = unicodedata.normalize("NFKD", value.strip()).replace("\u00aa", "a")
    text = "".join(c for c in text if not unicodedata.combining(c))
    if text in ("1", "2"):
        return int(text)
    if match := COPY_LABEL.fullmatch(text):
        if match[3]:
            return 1 if match[3].casefold() == "primeira" else 2
        return int(match[1] or match[2])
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
