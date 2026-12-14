"""Leitura de cadastros e associação exata de identidade a metadados do canal."""

import re
from dataclasses import dataclass
from datetime import datetime

from olx_finance.contracts.request import Channel, IdentityStatus, RequesterContext

from .normalize import Unreadable, center, name, tax_id
from .workbook import cell_value, sheets

CATALOG_ALIASES = {
    "center": (
        "centro de custo",
        "centro custo",
        "codigo cc",
        "cc",
        "codigo centro custo",
        "centro custo padrao",
        "centro de custo padrao",
        "cc padrao",
        "codigo",
    ),
    "department": ("area", "area dona", "area proprietaria", "departamento", "area solicitante"),
    "tax_id": ("cnpj", "cnpj fornecedor", "documento"),
    "name": ("nome", "nome fornecedor", "fornecedor", "razao social", "favorecido"),
    "alias": ("alias", "nome alternativo", "nome fantasia"),
    "email": ("email", "e mail", "email solicitante"),
    "slack": (
        "slack",
        "slack id",
        "id slack",
        "usuario slack",
        "slack user id",
        "id usuario slack",
    ),
    "requester": ("id solicitante", "solicitante id", "id", "matricula"),
}
CATALOG_HEADINGS = {alias: key for key, aliases in CATALOG_ALIASES.items() for alias in aliases}
REQUIRED = {
    "centers": {"center", "department"},
    "suppliers": {"tax_id", "name"},
    "requesters": {"department"},
}


@dataclass(frozen=True)
class CatalogRow:
    kind: str
    position: str
    values: dict[str, str] | None


def department(value: str) -> str:
    return name(value)


def email(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", value):
        raise ValueError("email")
    return value.casefold()


def slack(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"[A-Z][A-Z0-9]+", value):
        raise ValueError("slack")
    return value


def catalog_kind(keys: set[str]):
    if keys & {"email", "slack"} and REQUIRED["requesters"] <= keys:
        return "requesters"
    for kind in ("suppliers", "centers"):
        if REQUIRED[kind] <= keys:
            return kind
    return None


def catalog(data: bytes):
    for title, rows, numbers in sheets(data):
        columns = None
        kind = None
        for number, row in enumerate(rows, 1):
            if all(cell.value is None for cell in row):
                continue
            pos = f"aba:{title}/linha:{number}"
            labels = tuple(CATALOG_HEADINGS.get(name(str(cell.value))) for cell in row)
            keys = [key for key in labels if key]
            if header_kind := catalog_kind(set(keys)):
                if len(keys) == len(set(keys)):
                    kind, columns = header_kind, labels
                else:
                    kind, columns = None, None
                    yield CatalogRow("unknown", pos, None)
                continue
            if columns is None:
                yield CatalogRow("unknown", pos, None)
                continue
            values = {}
            for index, key in enumerate(columns):
                if key and index < len(row):
                    cell = cell_value(row[index], numbers, key)
                    if cell is not None and cell.strip() and not isinstance(cell, Unreadable):
                        values[key] = cell.strip()
            try:
                if not REQUIRED[kind] <= values.keys():
                    raise ValueError("campos_cadastrais_ausentes")
                if kind == "centers":
                    values["center"] = center(values["center"])
                if kind == "suppliers":
                    values["tax_id"] = tax_id(values["tax_id"])
                    if "center" in values:
                        try:
                            values["center"] = center(values["center"])
                        except ValueError:
                            values["invalid_center"] = values.pop("center")
                if kind == "requesters":
                    for channel, normalizer in (("email", email), ("slack", slack)):
                        if channel in values:
                            try:
                                values[channel] = normalizer(values[channel])
                            except ValueError:
                                values[f"invalid_{channel}"] = values.pop(channel)
                    if not values.keys() & {"email", "slack"}:
                        raise ValueError("metadados_ausentes")
                    values["requester"] = (
                        values.get("requester") or values.get("email") or values["slack"]
                    )
                if "department" in values:
                    values["department"] = department(values["department"])
                yield CatalogRow(kind, pos, values)
            except ValueError:
                yield CatalogRow(kind, pos, None)


def requester_context(
    connection,
    channel: Channel,
    sender: str | None,
    reference: datetime,
    *,
    conflicting: bool = False,
) -> RequesterContext:
    status = IdentityStatus.CONFLICTING if conflicting else IdentityStatus.UNKNOWN
    attrs = {}
    if sender and not conflicting:
        try:
            key = slack(sender) if channel == Channel.SLACK else email(sender)
        except ValueError:
            key = None
        if key:
            rows = connection.execute(
                "SELECT DISTINCT requester_id, department FROM requester_keys "
                "WHERE channel_key=? AND sender=?",
                ("slack" if channel == Channel.SLACK else "email", key),
            ).fetchall()
            if len(rows) > 1:
                status = IdentityStatus.CONFLICTING
            elif len(rows) == 1:
                status = IdentityStatus.RESOLVED
                attrs.update(requester_id=rows[0][0], department_id=rows[0][1])
    return RequesterContext(
        channel=channel,
        sender_id=sender or None,
        reference_at=reference,
        identity_status=status,
        **attrs,
    )
