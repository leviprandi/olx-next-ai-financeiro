"""Rascunhos determinísticos em PT-BR (PRI-05, D24), validação de saída e linha do CSV."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action, DecisionResult, PredictionRow
from olx_finance.policy.clues import Clues
from olx_finance.policy.decision import MAX_LISTED, natural_key

_LONG_DIGITS = re.compile(r"\d{9,}")
_BARCODE = re.compile(r"\d{5}[.\s]?\d{5}[.\s]+\d{5}[.\s]?\d{6}")
_ACCOUNT = re.compile(r"\b(?:conta|ag[êe]ncia|ag\.|c/c)\b", re.IGNORECASE)


class OutputViolation(ValueError):
    """Saída reprovada pela validação; o fluxo substitui por escalonamento seguro."""


@dataclass(frozen=True)
class PaymentFacts:
    """Atributos já autorizados do pagamento enviado, vindos do backend."""

    supplier: str
    payment_date: date
    amount_cents: int


def format_amount(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, centavos = divmod(abs(cents), 100)
    return f"{sign}R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"


def format_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def draft(decision: DecisionResult, facts: PaymentFacts | None, clues: Clues) -> str:
    if decision.action == Action.SEND:
        if facts is None:
            raise OutputViolation("envio sem fatos autorizados")
        return (
            "Olá! Segue o comprovante do pagamento ao fornecedor "
            f"{facts.supplier}, realizado em {format_date(facts.payment_date)}, "
            f"no valor de {format_amount(facts.amount_cents)}.\n"
            "Qualquer dúvida, é só avisar."
        )
    if decision.action == Action.CLARIFY:
        if decision.clarification_field is not None:
            ask = {
                Clue.SUPPLIER: "o fornecedor do pagamento",
                Clue.DATE: "a data exata do pagamento",
                Clue.AMOUNT: "o valor exato do pagamento",
            }[decision.clarification_field]
        elif clues.supplier_alternatives:
            ask = "o fornecedor do pagamento"
        elif len(clues.dates) != 1 or clues.dates[0].start != clues.dates[0].end:
            ask = (
                "a data ou o valor do pagamento"
                if len(clues.amounts) != 1 or clues.amounts[0].low != clues.amounts[0].high
                else "a data exata do pagamento"
            )
        elif len(clues.amounts) != 1 or clues.amounts[0].low != clues.amounts[0].high:
            ask = "o valor exato do pagamento"
        else:
            ask = "o fornecedor do pagamento"
        if not clues.has_supplier and not clues.protocols and decision.clarification_field is None:
            if ask != "o fornecedor do pagamento":
                ask = "o fornecedor e " + ask
        return (
            "Olá! Para localizar o comprovante, preciso de mais uma informação.\n"
            f"Poderia me informar {ask}?\n"
            "Assim que receber, dou andamento ao seu pedido."
        )
    return (
        "Olá! Recebi o seu pedido e vou encaminhá-lo ao time Financeiro.\n"
        "O Financeiro retornará o contato assim que possível."
    )


def validate_draft_shape(text: str, action: Action, *, forbidden: Iterable[str]) -> str:
    """Revalida rascunhos vindos da decisão ou de uma retomada persistida."""
    lines = text.splitlines()
    if not text.strip() or len(lines) > 5:
        raise OutputViolation("rascunho deve ter de uma a cinco linhas")
    if _LONG_DIGITS.search(text) or _BARCODE.search(text) or _ACCOUNT.search(text):
        raise OutputViolation("possível dado bancário no rascunho")
    folded = text.casefold()
    if any(token and token.casefold() in folded for token in forbidden):
        raise OutputViolation("rascunho contém referência não autorizada")
    if action != Action.SEND and re.search(r"R\$\s*\d", text):
        raise OutputViolation("valor monetário fora do envio autorizado")
    if action == Action.ESCALATE and "financeiro" not in folded:
        raise OutputViolation("escalonamento deve avisar o retorno do Financeiro")
    return text


def validate_draft(
    text: str, decision: DecisionResult, *, forbidden: Iterable[str], facts: PaymentFacts | None
) -> str:
    """Confere a forma e os fatos autorizados do rascunho."""
    validate_draft_shape(text, decision.action, forbidden=forbidden)
    if decision.action == Action.SEND:
        if facts is None or not all(
            item in text
            for item in (
                facts.supplier,
                format_date(facts.payment_date),
                format_amount(facts.amount_cents),
            )
        ):
            raise OutputViolation("envio deve citar fornecedor, data e valor")
    return text


def justification(decision: DecisionResult) -> str:
    return decision.reason.value + (f" — {decision.rule}" if decision.rule else "")


def to_row(decision: DecisionResult, text: str) -> PredictionRow:
    protocols = sorted(set(decision.references.protocols), key=natural_key)
    shown = protocols[:MAX_LISTED] + (["..."] if len(protocols) > MAX_LISTED else [])
    return PredictionRow(
        Id_pedido=decision.request_id,
        acao=decision.action,
        Protocolo=" | ".join(shown),
        Arquivo=decision.references.file or "",
        Justificativa=justification(decision),
        resposta_rascunho=text,
    )
