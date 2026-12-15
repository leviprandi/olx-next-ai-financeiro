"""Fronteira de cadastro usada pela política (solicitantes, centros e padrões de fornecedor).

O 1A fornece a implementação sobre o SQLite financeiro; o 1B depende só deste protocolo.
Os testes usam ``InMemoryDirectory``.
"""

import re
from dataclasses import dataclass, field
from typing import Protocol

from olx_finance.contracts.interpretation import Contract
from olx_finance.data.normalize import name

_CENTER = re.compile(r"^[A-Z]{2,}(?:-[A-Z0-9]+)+$")


def normalize_center(raw: str | None) -> str | None:
    """Normaliza somente representações inequívocas (caixa, espaços e separadores)."""
    if raw is None:
        return None
    candidate = re.sub(r"[\s_.]+", "-", raw.strip()).upper()
    return candidate if _CENTER.fullmatch(candidate) else None


class OrgDirectory(Protocol):
    def default_cost_center(self, supplier_id: str) -> str | None:
        """Centro padrão cadastral do fornecedor, se verificável."""
        ...

    def center_owner(self, center_id: str) -> str | None:
        """Área dona do centro (mesmo vocabulário de ``department_id``), se cadastrada."""
        ...

    def supplier_matches(
        self, literal: str, supplier_id: str, *, approximate: bool
    ) -> bool | None: ...

    def exact_supplier(self, literal: str) -> str | None:
        """Identificador cadastral inequívoco para a menção literal."""
        ...

    def supplier_name(self, supplier_id: str) -> str | None:
        """Nome do fornecedor para o rascunho de envio; ausente usa o identificador."""
        ...


class PolicyConfig(Contract):
    """Parâmetros normativos centralizados e validados (D22); o LLM não os altera."""

    payroll_center: str = "CC-RH-02"
    payroll_departments: frozenset[str] = frozenset({"RH", "Finanças"})


@dataclass
class InMemoryDirectory:
    defaults: dict[str, str] = field(default_factory=dict)
    owners: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)

    def default_cost_center(self, supplier_id: str) -> str | None:
        return normalize_center(self.defaults.get(supplier_id))

    def center_owner(self, center_id: str) -> str | None:
        normalized = normalize_center(center_id)
        return None if normalized is None else self.owners.get(normalized)

    def supplier_name(self, supplier_id: str) -> str | None:
        return self.names.get(supplier_id)

    def exact_supplier(self, literal: str) -> str | None:
        if literal in self.names:
            return literal
        matches = [
            supplier for supplier, known in self.names.items() if name(known) == name(literal)
        ]
        return matches[0] if len(matches) == 1 else None

    def supplier_matches(self, literal: str, supplier_id: str, *, approximate: bool) -> bool | None:
        known = self.supplier_name(supplier_id)
        return None if known is None else name(known) == name(literal)
