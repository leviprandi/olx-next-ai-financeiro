"""Interpretação determinística de datas e valores citados no pedido (IDP-03, IDP-04).

Nada aqui infere atributos ausentes: o que não puder ser resolvido de forma inequívoca
devolve ``None`` e o verificador trata o indício como desconhecido, nunca como incompatível.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from olx_finance.contracts.request import SAO_PAULO
from olx_finance.data.query import contextual_civil_date, numeric_month_range

MONTHS = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}


def fold(text: str) -> str:
    """Minúsculas sem acentos, para comparar expressões da linguagem natural."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


@dataclass(frozen=True)
class DateWindow:
    start: date
    end: date

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


_FULL = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})$")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_PARTIAL = re.compile(r"^(\d{1,2})[/.-](\d{1,2})$")
_WORDED = re.compile(r"^(?:dia\s+)?(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?$")
_MONTH = re.compile(
    r"^(?:(?:no\s+|em\s+)?(?:o\s+)?m[eê]s\s+de\s+|em\s+|no\s+)?([a-z]+)(?:\s+de\s+(\d{4}))?$"
)
RELATIVE_WORDS = re.compile(
    r"\b(hoje|ontem|anteontem|semana\s+(?:passada|anterior)|(?:essa|esta)\s+semana"
    r"|m[eê]s\s+(?:passado|anterior)|(?:esse|este)\s+m[eê]s)\b",
    re.IGNORECASE,
)


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _contextual_year(month: int, day: int, reference: date) -> date | None:
    try:
        return contextual_civil_date(month, day, reference)
    except ValueError:
        return None


def _month_window(year: int, month: int) -> DateWindow:
    first = date(year, month, 1)
    following = date(year + month // 12, month % 12 + 1, 1)
    return DateWindow(first, following - timedelta(days=1))


def date_precision(literal: str) -> str:
    """Retorna ``exata``, ``parcial`` ou ``relativa`` conforme a forma expressa."""
    text = fold(literal).strip()
    if RELATIVE_WORDS.search(text) or (
        _MONTH.fullmatch(text) and _first_word(text) in MONTHS and not _WORDED.fullmatch(text)
    ):
        return "relativa"
    if _FULL.fullmatch(text) or _ISO.fullmatch(text):
        return "exata"
    worded = _WORDED.fullmatch(text)
    if worded:
        return "exata" if worded.group(3) else "parcial"
    return "parcial"


def _first_word(text: str) -> str:
    match = re.search(r"[a-z]+$", re.sub(r"\s+de\s+\d{4}$", "", text))
    return match.group(0) if match else ""


def resolve_date(literal: str, reference_at: datetime) -> DateWindow | None:
    """Resolve a expressão no fuso de São Paulo, conforme o instante do pedido."""
    if reference_at.utcoffset() is None:
        return None
    text = fold(literal).strip(" .,;")
    today = reference_at.astimezone(SAO_PAULO).date()
    if text == "hoje":
        return DateWindow(today, today)
    if text == "ontem":
        return DateWindow(today - timedelta(days=1), today - timedelta(days=1))
    if text == "anteontem":
        return DateWindow(today - timedelta(days=2), today - timedelta(days=2))
    monday = today - timedelta(days=today.weekday())
    if re.fullmatch(r"(?:na\s+|a\s+)?semana\s+(?:passada|anterior)", text):
        return DateWindow(monday - timedelta(days=7), monday - timedelta(days=1))
    if re.fullmatch(r"(?:nessa|nesta|essa|esta)\s+semana", text):
        return DateWindow(monday, monday + timedelta(days=6))
    if re.fullmatch(r"(?:no\s+|o\s+)?mes\s+(?:passado|anterior)", text):
        previous = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        return _month_window(previous.year, previous.month)
    if re.fullmatch(r"(?:neste|nesse|este|esse)\s+mes", text):
        return _month_window(today.year, today.month)
    if match := _ISO.fullmatch(text):
        found = _safe(int(match[1]), int(match[2]), int(match[3]))
        return None if found is None else DateWindow(found, found)
    if match := _FULL.fullmatch(text):
        year = int(match[3]) + (2000 if len(match[3]) == 2 else 0)
        found = _safe(year, int(match[2]), int(match[1]))
        return None if found is None else DateWindow(found, found)
    if match := _PARTIAL.fullmatch(text):
        found = _contextual_year(int(match[2]), int(match[1]), today)
        return None if found is None else DateWindow(found, found)
    try:
        numeric_month = numeric_month_range(literal.strip())
    except ValueError:
        return None
    if numeric_month is not None:
        return DateWindow(numeric_month.lower, numeric_month.upper)
    if match := _WORDED.fullmatch(text):
        month = MONTHS.get(match[2])
        if month is None:
            return None
        if match[3]:
            found = _safe(int(match[3]), month, int(match[1]))
        else:
            found = _contextual_year(month, int(match[1]), today)
        return None if found is None else DateWindow(found, found)
    if match := _MONTH.fullmatch(text):
        month = MONTHS.get(match[1])
        if month is None:
            return None
        year = int(match[2]) if match[2] else today.year
        window = _month_window(year, month)
        if not match[2] and window.start > today:
            window = _month_window(year - 1, month)
        return window
    return None


@dataclass(frozen=True)
class Money:
    cents: int
    tolerance_cents: int = 0  # Meia unidade da última precisão expressa, se aproximado.
    signed: bool = False


_MONEY = re.compile(
    r"^(?:r\$\s*)?(?P<sign>[+-]?)(?P<whole>\d{1,3}(?:\.\d{3})+|\d+)"
    r"(?:,(?P<fraction>\d+))?(?:\s*(?P<scale>mil|milhao|milhoes|k))?$"
)
_QUALIFIER = re.compile(
    r"(?:cerca\s+de|aproximadamente|por\s+volta\s+de|uns|umas|em\s+torno\s+de"
    r"|mais\s+ou\s+menos|na\s+casa\s+d[eo]s?|~)\s*(?:r\$\s*)?$"
)
MAGNITUDE = {"mil": 1_000, "k": 1_000, "milhao": 1_000_000, "milhoes": 1_000_000}


def has_magnitude_word(literal: str) -> bool:
    match = _MONEY.fullmatch(fold(literal).strip())
    return bool(match and match["scale"])


def has_approximation_cue(before: str) -> bool:
    return bool(_QUALIFIER.search(fold(before)))


def parse_money(literal: str, *, approximate: bool = False) -> Money | None:
    """Converte ``R$ 1.234,56``/``12,8 mil`` em centavos inteiros, sem float.

    Valor aproximado recebe a janela experimental da meia unidade da última casa
    expressa (``15,4 mil`` => ±R$ 50), conforme IDP-04.
    """
    match = _MONEY.fullmatch(fold(literal).strip())
    if not match:
        return None
    whole = match["whole"].replace(".", "")
    fraction = match["fraction"] or ""
    scale = MAGNITUDE.get(match["scale"] or "", 1)
    sign = match["sign"]
    try:
        value = Decimal(f"{whole}.{fraction}" if fraction else whole)
    except InvalidOperation:
        return None
    reais = value * scale
    exact_cents = reais * 100
    if exact_cents != exact_cents.to_integral_value():
        return None
    cents = int(exact_cents) * (-1 if sign == "-" else 1)
    if not (approximate or match["scale"]):
        return Money(cents, signed=bool(sign))
    if fraction:
        unit = Decimal(1).scaleb(-len(fraction)) * scale
    elif match["scale"]:
        unit = Decimal(scale)
    else:
        stripped = whole.rstrip("0")
        unit = Decimal(1).scaleb(len(whole) - len(stripped)) * scale if stripped else scale
    half = (unit / 2 * 100).to_integral_value(rounding=ROUND_HALF_UP)
    return Money(cents, int(half), bool(sign))


def normalize_token(value: str) -> str:
    """Chave de comparação de protocolo: sem espaços, acentos ou caixa."""
    return re.sub(r"[\s]+", "", fold(value))
