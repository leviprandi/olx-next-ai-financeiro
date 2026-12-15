"""Sinais estruturais de trechos não segmentados, usados só para delimitar relevância.

Um token em trecho livre ou truncado nunca é identidade verificada nem escopo exclusivo:
os sinais servem para demonstrar incompatibilidade de trechos delimitados e para separar
conteúdo comprovadamente não financeiro de lacunas relevantes.
"""

import re
from dataclasses import dataclass

from . import normalize as norm

LOOSE = re.compile(r"(?<![0-9])([0-9]{4})[^0-9]{0,3}([0-9]{6})(?![0-9])")
TAX_TOKEN = re.compile(
    r"(?<![0-9])(?:[0-9]{14}|[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2})(?![0-9])"
)
DATE_TOKEN = re.compile(
    r"(?<![0-9])(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{2,4}|20[0-9]{6})"
    r"(?![0-9])"
)
AMOUNT_TOKEN = re.compile(
    r"(?<![0-9.,])[+-]?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)[.,][0-9]{2}(?![0-9])"
)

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

    @property
    def strong(self) -> bool:
        return bool(self.protocols or self.loose or self.tax_ids or (self.dated and self.valued))


def extract(text: str | None) -> Hints:
    text = text or ""
    return Hints(
        protocols=frozenset(f"PAG-{m[1]}-{m[2]}" for m in norm.PROTO.finditer(text)),
        loose=frozenset(m[1] + m[2] for m in LOOSE.finditer(text)),
        tax_ids=frozenset(re.sub(r"\D", "", m[0]) for m in TAX_TOKEN.finditer(text)),
        dated=bool(DATE_TOKEN.search(text)),
        valued=bool(AMOUNT_TOKEN.search(text)),
    )


def single_record_text(text: str) -> bool:
    """Texto livre cujos limites cabem num único registro possível.

    Nenhum limite estrutural separa as partes de um mesmo nó de texto (linhas, CDATA
    fundido, sequências na mesma linha). Mais de uma linha não vazia ou mais de um sinal
    do mesmo tipo (protocolo, CNPJ, data, valor) indica possíveis registros distintos. O
    trecho então não pode ser excluído pelos sinais de uma das partes.
    """
    if sum(1 for line in text.splitlines() if line.strip()) > 1:
        return False
    hints = extract(text)
    return (
        len(hints.loose | {loose_key(p) for p in hints.protocols}) <= 1
        and len(hints.tax_ids) <= 1
        and len(DATE_TOKEN.findall(text)) <= 1
        and len(AMOUNT_TOKEN.findall(text)) <= 1
    )


def loose_key(protocol: str) -> str:
    return protocol.removeprefix("PAG-").replace("-", "")


def classify(reason: str | None, bounded: bool, fragment: str | None, hints: Hints) -> str:
    """Classificação estrutural de uma lacuna; ausência de evidência nunca a descarta."""
    if hints.strong:
        return FRAGMENT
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
