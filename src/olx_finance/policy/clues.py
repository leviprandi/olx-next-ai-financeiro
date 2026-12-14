"""Indícios ativos do pedido, derivados da interpretação validada (sem consultar dados)."""

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from olx_finance.agent.temporal import DateWindow, normalize_token, parse_money, resolve_date
from olx_finance.contracts.interpretation import (
    Clue,
    InterpretedRequest,
    Mention,
    MentionStatus,
    Precision,
)
from olx_finance.data import normalize as norm


class Compat(StrEnum):
    COMPATIBLE = "compativel"
    INCOMPATIBLE = "incompativel"
    UNKNOWN = "desconhecido"


@dataclass(frozen=True)
class AmountRange:
    low: int
    high: int

    def contains(self, cents: int) -> bool:
        # Compara magnitudes: o sinal do layout (estornos) não faz parte da linguagem do pedido.
        return self.low <= abs(cents) <= self.high


@dataclass
class Clues:
    protocols: set[str] = field(default_factory=set)
    protocols_alternative: bool = False
    excluded_protocols: set[str] = field(default_factory=set)
    amounts: list[AmountRange] = field(default_factory=list)
    excluded_amounts: list[AmountRange] = field(default_factory=list)
    dates: list[DateWindow] = field(default_factory=list)
    excluded_dates: list[DateWindow] = field(default_factory=list)
    suppliers: list[str] = field(default_factory=list)
    supplier_alternatives: bool = False
    tax_ids: list[str] = field(default_factory=list)
    centers: list[str] = field(default_factory=list)
    material: list[Mention] = field(default_factory=list)
    unresolved: list[Clue] = field(default_factory=list)

    @property
    def has_supplier(self) -> bool:
        return bool(self.suppliers or self.tax_ids)

    @property
    def discriminators(self) -> int:
        return sum((self.has_supplier, bool(self.amounts), bool(self.dates), bool(self.centers)))


def _amount_range(mention: Mention) -> AmountRange | None:
    money = parse_money(mention.literal, approximate=mention.precision == Precision.APPROXIMATE)
    if money is None:
        return None
    return AmountRange(money.cents - money.tolerance_cents, money.cents + money.tolerance_cents)


def protocol_key(value: str) -> str:
    try:
        return norm.protocol(value)
    except ValueError:
        return normalize_token(value)


def extract_clues(interpretation: InterpretedRequest, reference_at: datetime) -> Clues:
    clues = Clues()
    for mention in interpretation.mentions:
        if mention.precision == Precision.INFERRED:
            continue
        clues.material.append(mention)
        active = mention.status in (MentionStatus.AFFIRMED, MentionStatus.ALTERNATIVE)
        match mention.field:
            case Clue.PROTOCOL:
                token = protocol_key(mention.literal)
                (clues.protocols if active else clues.excluded_protocols).add(token)
                clues.protocols_alternative |= mention.status == MentionStatus.ALTERNATIVE
            case Clue.AMOUNT:
                found = _amount_range(mention)
                if found is None:
                    clues.unresolved.append(Clue.AMOUNT)
                else:
                    (clues.amounts if active else clues.excluded_amounts).append(found)
            case Clue.DATE:
                window = resolve_date(mention.literal, reference_at)
                if window is None:
                    clues.unresolved.append(Clue.DATE)
                else:
                    (clues.dates if active else clues.excluded_dates).append(window)
            case Clue.SUPPLIER if active:
                clues.suppliers.append(mention.literal)
                clues.supplier_alternatives |= mention.status == MentionStatus.ALTERNATIVE
            case Clue.TAX_ID if active:
                clues.tax_ids.append(mention.literal)
            case Clue.COST_CENTER if active:
                clues.centers.append(mention.literal)
    return clues


def date_matches(windows: list[DateWindow], day: date) -> bool:
    return any(window.contains(day) for window in windows)
