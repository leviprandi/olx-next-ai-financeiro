"""Indícios positivos de identidade, preservados separadamente de fatos válidos."""

import re

from lxml import etree

from . import normalize as norm
from .parsers import leaf, strict_xml

NON_FINANCIAL = "nao_financeiro"
GAP = "lacuna"
NEUTRAL_REASONS = frozenset(("aba_vazia", "arquivo_vazio", "linha_total"))

# Só nos valores de um campo de protocolo já identificado pelo layout.
# O marcador e o ano do formato documentado ancoram a pista. Pontuação
# separadora e dano periférico não convertem o valor em protocolo canônico.
PROTOCOL_TRACE = re.compile(r"PAG[ ._/-]*([0-9]{4})[ ._/-]*([0-9]{1,6})", re.ASCII | re.I)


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


def xml_duplicate_comparison(original: str | None, protocol: str) -> bytes | None:
    """Canoniza o registro completo, removendo só a repetição comprovada do campo."""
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
        for match in PROTOCOL_TRACE.finditer(value or ""):
            yield "protocol", f"PAG-{match[1]}-{match[2]}"
    for match in norm.TAX.finditer(tax_id or ""):
        yield "tax_id", norm.tax_id(match[0])
