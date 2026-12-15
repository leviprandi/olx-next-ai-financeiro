"""Indícios positivos de identidade, preservados separadamente de fatos válidos."""

import re
import unicodedata

from lxml import etree

from . import normalize as norm
from .parsers import leaf, strict_xml

NON_FINANCIAL = "nao_financeiro"
GAP = "lacuna"
NEUTRAL_REASONS = frozenset(("aba_vazia", "arquivo_vazio", "linha_total"))

# Só nos valores de um campo de protocolo já identificado pelo layout.
# O marcador e o ano ancoram o rastro de sequência parcial. Se o dano
# atingir o início do marcador, só serve o restante integral do campo.
# Marcadores danificados só valem em campo de identidade já mapeado.
PROTOCOL_TRACE = re.compile(
    r"(?:PAG|(?<![A-Z])(?:AG|G|PA|PG|P))[ ._/-]*([0-9]{4})[ ._/-]*([0-9]{1,6})(?![0-9])",
    re.ASCII | re.IGNORECASE,
)
PROTOCOL_TAIL = re.compile(r"[ ._/-]*([0-9]{4})[ ._/-]*([0-9]{6})", re.ASCII)
FRAGMENT_PROTOCOL = re.compile(r"(?<![\w])PAG[ ._/-]*[0-9]{4}[ ._/-]*[0-9]{6}(?![0-9])", re.I)
FRAGMENT_DATE = re.compile(
    r"(?<![\w/-])(?:[0-9]{4}[-/][0-9]{2}[-/][0-9]{2}|"
    r"[0-9]{2}[-/][0-9]{2}[-/][0-9]{4}|[0-9]{8}|"
    r"[0-9]{1,2}(?: de |[ /.-])[a-zç]+(?: de |[ /.-])[0-9]{4})(?![\w/-])",
    re.I,
)
FRAGMENT_AMOUNT = re.compile(r"(?<![\w/-])[+-]?[0-9]+[.,][0-9]{1,2}(?![\w/-])")


def fragment_observations(fragment: str, *, structural_date: bool = False):
    """Pistas de trechos não mapeados, preservadas sem promover campos a fatos."""
    for match in FRAGMENT_PROTOCOL.finditer(fragment):
        for _, token in identity_traces(match[0], None):
            yield "fragment_protocol", token
    if structural_date or FRAGMENT_AMOUNT.search(fragment):
        for match in FRAGMENT_DATE.finditer(fragment):
            literal = match[0]
            try:
                day = norm.payment_date(literal)
            except ValueError:
                continue
            yield "fragment_date", day.isoformat()


def _xml_protocol_nodes(original: str | None) -> tuple:
    """Reabre somente elementos que o parser identificou como campo de protocolo."""
    if not original or not original.startswith("<"):
        return ()
    try:
        fragment = strict_xml(f"<evidencia>{original}</evidencia>".encode())
    except etree.XMLSyntaxError, ValueError:
        return ()
    if (fragment.text or "").strip() or any(
        child.tag != "protocolo" or (child.tail or "").strip() for child in fragment
    ):
        return ()
    return tuple(fragment)


def xml_protocol_values(original: str | None) -> tuple[str, ...]:
    """A verificação integral só usa folhas diretas, sem estrutura concorrente."""
    nodes = _xml_protocol_nodes(original)
    if len(nodes) < 2 or any(child.attrib or len(child) for child in nodes):
        return ()
    return tuple(leaf(child) for child in nodes)


def verified_xml_protocol(original: str | None) -> str | None:
    try:
        values = {norm.protocol(value) for value in xml_protocol_values(original)}
    except ValueError:
        return None
    return next(iter(values)) if len(values) == 1 else None


def xml_duplicate_comparison(original: str | None, protocol: str) -> bytes | None:
    """Compara o XML completo com protocolo e valor na representação normativa."""
    if not original:
        return None
    try:
        node = strict_xml(original.encode())
        leaves = node.findall("protocolo")
        valid = leaves and all(
            not item.attrib
            and not len(item)
            and not (item.tail or "").strip()
            and norm.protocol(leaf(item)) == protocol
            for item in leaves
        )
        if node.tag != "pagamento" or not valid:
            return None
        amounts = node.findall("valor")
        if len(amounts) != 1 or amounts[0].attrib or len(amounts[0]):
            return None
        # O XML v1 declara reais. A cópia de comparação usa os centavos
        # assinados desse layout e conserva a árvore de origem no snapshot.
        amounts[0].text = str(norm.amount(leaf(amounts[0])))
        leaves[0].text = protocol
        for item in leaves[1:]:
            node.remove(item)
        return etree.tostring(node, method="c14n")
    except etree.LxmlError, ValueError:
        return None


def identity_traces(protocol, tax_id, *, xml_duplicate=False):
    """Os rastros não comprovam identidade nem excluem outra ocorrência."""
    values = (
        (part for child in _xml_protocol_nodes(protocol) for part in child.itertext())
        if xml_duplicate
        else (protocol,)
    )
    for value in values:
        if not value:
            continue
        compatible = unicodedata.normalize("NFKC", value)
        standardized = "".join(
            "-" if unicodedata.category(char) in ("Pd", "Cf") or char == "−" else char
            for char in compatible
        )
        probe = " ".join(standardized.split())
        for match in PROTOCOL_TRACE.finditer(probe):
            yield "protocol", f"PAG-{match[1]}-{match[2]}"
        if match := PROTOCOL_TAIL.fullmatch(probe):
            yield "protocol", f"PAG-{match[1]}-{match[2]}"
    for match in norm.TAX.finditer(tax_id or ""):
        yield "tax_id", norm.tax_id(match[0])
