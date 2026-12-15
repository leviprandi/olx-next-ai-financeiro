"""Hipóteses de vínculo por fatos de uma única ocorrência, com centavos assinados."""

from itertools import combinations

from olx_finance.contracts.retrieval import PaymentOccurrence

LINK_FIELDS = ("supplier_id", "payment_date", "amount_cents")
LINK_PAIRS = tuple(combinations(LINK_FIELDS, 2))


def material_link(left: PaymentOccurrence, right: PaymentOccurrence) -> bool:
    """Duas concordâncias verificadas mantêm possibilidade de via ou conflito."""
    values = (getattr(left, field).value for field in LINK_FIELDS)
    return (
        sum(
            value is not None and value == getattr(right, field).value
            for field, value in zip(LINK_FIELDS, values)
        )
        >= 2
    )
