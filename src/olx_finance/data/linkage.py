"""Compatibilidade de um auxiliar sem protocolo com os atributos de um pagamento vinculado."""

from collections.abc import Iterable

from olx_finance.contracts.retrieval import PaymentOccurrence, Quality


def _present(fact) -> bool:
    return fact.quality == Quality.PRESENT


def linked_attributes(occurrences: Iterable[PaymentOccurrence]) -> dict[str, set]:
    """Valores confiáveis (presentes) das ocorrências do protocolo, por atributo comparável."""
    values: dict[str, set] = {"supplier_id": set(), "payment_date": set(), "amount": set()}
    for item in occurrences:
        if _present(item.supplier_id):
            values["supplier_id"].add(item.supplier_id.value)
        if _present(item.payment_date):
            values["payment_date"].add(item.payment_date.value)
        if _present(item.amount_cents):
            values["amount"].add(abs(item.amount_cents.value))
    return values


def aux_incompatible(aux: PaymentOccurrence, linked: dict[str, set]) -> bool:
    """Incompatibilidade material demonstrada: atributo presente nos dois lados e sempre distinto.

    Atributo ausente em qualquer lado não prova incompatibilidade nem concordância.
    """
    return (
        (
            _present(aux.supplier_id)
            and bool(linked["supplier_id"])
            and aux.supplier_id.value not in linked["supplier_id"]
        )
        or (
            _present(aux.payment_date)
            and bool(linked["payment_date"])
            and aux.payment_date.value not in linked["payment_date"]
        )
        or (
            _present(aux.amount_cents)
            and bool(linked["amount"])
            and abs(aux.amount_cents.value) not in linked["amount"]
        )
    )
