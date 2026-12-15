"""Sinais estruturais de trechos não segmentados, usados só para delimitar relevância.

Um token em trecho livre ou truncado nunca é identidade verificada nem escopo exclusivo:
os sinais servem para demonstrar incompatibilidade de trechos delimitados e para separar
conteúdo comprovadamente não financeiro de lacunas relevantes.
"""

import re
from dataclasses import dataclass

from . import normalize as norm

LOOSE = re.compile(r"(?<![0-9])([0-9]{4})[^0-9]{0,3}([0-9]{6})(?![0-9])")
# Reconhecimento derivado dos normalizadores (normalize.py): mesmas formas, mesmos limites.
PROTOCOL_TOKEN = re.compile(rf"(?<![0-9A-Za-z])(?:{norm.PROTO.pattern})(?![0-9])", re.ASCII | re.I)
TAX_TOKEN = re.compile(rf"(?<![0-9])(?:{norm.TAX.pattern})(?![0-9])")
TEXTUAL_DATE = re.compile(rf"(?<![0-9])(?:{norm.TEXTUAL.pattern})(?![0-9])", re.I)
# Sequência numérica máxima, com sinal e ``R$`` opcionais: candidata a data ou valor.
NUMERIC = re.compile(r"(R\$\s*)?([+-]?)([0-9]+(?:[.,/-][0-9]+)*)")

# Lacunas cujo conteúdo, sem sinal financeiro forte, não pode ocultar um pagamento.
STRUCTURAL_REASONS = frozenset(
    {
        "linha_antes_do_cabecalho",
        "texto_nao_segmentado",
        "elemento_desconhecido",
        "elemento_nao_segmentado",
        "aba_vazia",
        "arquivo_vazio",
    }
)

MARKUP_REASONS = frozenset(
    {"texto_nao_segmentado", "elemento_desconhecido", "elemento_nao_segmentado"}
)
NON_FINANCIAL = "nao_financeiro"
FRAGMENT = "fragmento"
GAP = "lacuna"


@dataclass(frozen=True)
class Hints:
    protocols: frozenset[str]
    loose: frozenset[str]
    tax_ids: frozenset[str]
    dated: bool
    valued: bool
    # Campo nomeado como protocolo, CNPJ, data ou valor: nunca comprovadamente não financeiro.
    explicit: bool = False

    @property
    def strong(self) -> bool:
        return bool(self.protocols or self.loose or self.tax_ids or (self.dated and self.valued))


def _is_date(token: str) -> bool:
    """Forma de data em texto livre, como em ``payment_date``. O calendário pode ser
    inválido ou o século indeterminado: ainda é evidência, nunca fato. Oito dígitos sem
    separador são um número sem contexto e só valem num campo de data."""
    return bool(norm.ISO_DATE.fullmatch(token) or norm.SEPARATED.fullmatch(token))


def _is_amount(prefix: str, sign: str, token: str) -> bool:
    """Valor aceito por ``amount``. Sem contexto, só com casas decimais ou ``R$``."""
    if not (prefix or "," in token or "." in token):
        return False
    try:
        norm.amount(sign + token)
    except ValueError:
        return False
    return True


def scan(text: str | None, field: str | None = None):
    """Ocorrências reconhecidas por tipo. Um ``field`` (protocol, tax_id, date, amount) é só o
    contexto do próprio valor: garante um sinal do seu tipo mesmo inválido ou fora das formas
    livres, sem associá-lo a outros campos. Valores inválidos não geram protocolo nem CNPJ.
    """
    text = text or ""
    protocols = [f"PAG-{m[1]}-{m[2]}" for m in PROTOCOL_TOKEN.finditer(text)]
    taxes = [re.sub(r"\D", "", m[0]) for m in TAX_TOKEN.finditer(text)]
    dates = [m[0] for m in TEXTUAL_DATE.finditer(text) if norm.MONTH_NAMES.get(norm.name(m[2]))]
    amounts = []
    for m in NUMERIC.finditer(text):
        if _is_date(m[3]):
            dates.append(m[3])
        elif _is_amount(m[1], m[2], m[3]):
            amounts.append(m[0])
    if field == "date" and not dates and text.strip():
        dates.append(text)
    if field == "amount" and not amounts and text.strip():
        amounts.append(text)
    explicit = field in ("protocol", "tax_id", "date", "amount") and bool(text.strip())
    return protocols, taxes, dates, amounts, explicit


def extract(text: str | None, field: str | None = None) -> Hints:
    protocols, taxes, dates, amounts, explicit = scan(text, field)
    return Hints(
        protocols=frozenset(protocols),
        loose=frozenset(m[1] + m[2] for m in LOOSE.finditer(text or "")),
        tax_ids=frozenset(taxes),
        dated=bool(dates),
        valued=bool(amounts),
        explicit=explicit,
    )


def single_record_text(text: str, field: str | None = None) -> bool:
    """Texto livre cujos limites cabem num único registro possível.

    Nenhum limite estrutural separa as partes de um mesmo valor (linhas, CDATA fundido,
    sequências na mesma linha). Mais de uma linha não vazia ou mais de um sinal do mesmo
    tipo, pelo mesmo reconhecimento de ``extract``, indica possíveis registros distintos. O
    trecho então não pode ser excluído pelos sinais de uma das partes.
    """
    if sum(1 for line in text.splitlines() if line.strip()) > 1:
        return False
    protocols, taxes, dates, amounts, _ = scan(text, field)
    loose = {m[1] + m[2] for m in LOOSE.finditer(text)}
    return (
        len(loose | {loose_key(p) for p in protocols}) <= 1
        and len(set(taxes)) <= 1
        and len(dates) <= 1
        and len(amounts) <= 1
    )


def loose_key(protocol: str) -> str:
    return protocol.removeprefix("PAG-").replace("-", "")


def classify(reason: str | None, bounded: bool, fragment: str | None, hints: Hints) -> str:
    """Classificação estrutural de uma lacuna; ausência de evidência nunca a descarta."""
    if hints.strong:
        return FRAGMENT
    if hints.explicit:
        return GAP
    if reason in STRUCTURAL_REASONS and bounded and fragment is not None:
        # Marcação (atributos ou filhos) pode carregar campos financeiros: nunca é comprovada
        # como não financeira só pela tag desconhecida ou pela ausência de protocolo.
        if "<" in fragment and reason != "aba_vazia":
            return GAP
        if reason in MARKUP_REASONS and (hints.dated or hints.valued):
            return GAP
        return NON_FINANCIAL
    return GAP


def incompatible(
    hints_protocols: frozenset[str],
    hints_loose: frozenset[str],
    hints_tax: frozenset[str],
    *,
    bounded: bool,
    protocols: frozenset[str] = frozenset(),
    tax_ids: frozenset[str] = frozenset(),
) -> bool:
    """Incompatibilidade demonstrada de um trecho delimitado com protocolo ou CNPJ do pedido.

    Trechos truncados e sem sinal comparável permanecem em aberto.
    """
    if not bounded:
        return False
    if protocols and (hints_protocols or hints_loose):
        keys = {loose_key(p) for p in protocols}
        if hints_protocols & protocols or hints_loose & keys:
            # Coincidência de protocolo: a divergência de CNPJ é possível conflito material.
            return False
        return True
    return bool(tax_ids and hints_tax and not (hints_tax & tax_ids))
