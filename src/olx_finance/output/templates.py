"""Rascunhos determinísticos em PT-BR (PRI-05, D24), validação de saída e linha do CSV."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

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


def _missing(clues: Clues) -> list[str]:
    missing = []
    if not clues.has_supplier:
        missing.append("o fornecedor")
    if not clues.dates:
        missing.append("a data")
    if not clues.amounts:
        missing.append("o valor")
    return missing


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
        missing = _missing(clues)
        if not clues.dates and not clues.amounts:
            ask = "a data ou o valor do pagamento"
            extra = [m for m in missing if m == "o fornecedor"]
            ask = " e ".join([*extra, ask]) if extra else ask
        elif missing:
            ask = " e ".join(missing)
        else:
            ask = "a data ou o valor exato do pagamento"
        return (
            "Olá! Para localizar o comprovante, preciso de mais uma informação.\n"
            f"Poderia me informar {ask}?\n"
            "Assim que receber, dou andamento ao seu pedido."
        )
    return (
        "Olá! Recebi o seu pedido e vou encaminhá-lo ao time Financeiro.\n"
        "O Financeiro retornará o contato assim que possível."
    )


def validate_draft(
    text: str, decision: DecisionResult, *, forbidden: Iterable[str], facts: PaymentFacts | None
) -> str:
    """Rejeita rascunho fora do formato, com dado bancário ou referência não autorizada."""
    lines = text.splitlines()
    if not text.strip() or len(lines) > 5:
        raise OutputViolation("rascunho deve ter de uma a cinco linhas")
    if _LONG_DIGITS.search(text) or _BARCODE.search(text) or _ACCOUNT.search(text):
        raise OutputViolation("possível dado bancário no rascunho")
    folded = text.casefold()
    for token in forbidden:
        if token and token.casefold() in folded:
            raise OutputViolation("rascunho contém referência não autorizada")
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
    elif re.search(r"R\$\s*\d", text):
        raise OutputViolation("valor monetário fora do envio autorizado")
    if decision.action == Action.ESCALATE and "financeiro" not in folded:
        raise OutputViolation("escalonamento deve avisar o retorno do Financeiro")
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
