"""Indícios positivos originados em campos de identidade definidos pelo layout."""

import re

from . import normalize as norm

NON_FINANCIAL = "nao_financeiro"
GAP = "lacuna"
NEUTRAL_REASONS = frozenset(("aba_vazia", "arquivo_vazio", "linha_total"))

# Prefixo do campo integral danificado: a partir do identificador de ano e de
# parte da sequência do próprio protocolo. Só aproxima candidatos para revisão.
PARTIAL_PROTOCOL = re.compile(r"PAG[- ]?([0-9]{4})[- ]?([0-9]{1,6})", re.ASCII | re.I)


def identity_traces(protocol, tax_id):
    """Ler somente o início de um campo conhecido, jamais texto livre ou moeda."""
    if protocol and (match := PARTIAL_PROTOCOL.match(protocol.strip())):
        yield "protocol", f"PAG-{match[1]}-{match[2]}"
    if tax_id and (match := norm.TAX.match(tax_id.strip())):
        yield "tax_id", norm.tax_id(match[0])
