"""Leitura XLSX passiva, com inspeção da representação exata das células numéricas."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring, iterparse
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl.utils.datetime import WINDOWS_EPOCH

from . import normalize as norm
from .normalize import ExcelNumber, Observed, Unreadable, serial_date
from .parsers import HEADINGS, Record, gap

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
MAX_EXPANDED = 128 * 1024 * 1024
MAX_ROWS = 250_000
MAX_COLS = 256


def check_archive(archive: ZipFile) -> None:
    total = 0
    entries = archive.infolist()
    if len(entries) > 2_000 or len({entry.filename.casefold() for entry in entries}) != len(
        entries
    ):
        raise ValueError("membros_zip")
    for entry in entries:
        path = PurePosixPath(entry.filename)
        lower = entry.filename.casefold()
        total += entry.file_size
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in entry.filename
            or entry.flag_bits & 1
            or (entry.external_attr >> 16) & 0o170000 == 0o120000
            or total > MAX_EXPANDED
            or entry.file_size > 1_000 * max(1, entry.compress_size)
            or any(
                part in lower
                for part in (
                    "vbaproject",
                    "externallinks/",
                    "activex/",
                    "embeddings/",
                    "macrosheets/",
                    "connections.xml",
                )
            )
        ):
            raise ValueError("xlsx_conteudo_inseguro")
        if lower == "[content_types].xml":
            root = fromstring(archive.read(entry), forbid_dtd=True)
            if any(
                any(
                    term in item.get("ContentType", "").casefold()
                    for term in ("macroenabled", "activex", "oleobject", "externallink")
                )
                for item in root
            ):
                raise ValueError("xlsx_conteudo_ativo")
        if lower.endswith(".rels"):
            root = fromstring(archive.read(entry), forbid_dtd=True)
            if any(rel.get("TargetMode", "").casefold() == "external" for rel in root):
                raise ValueError("xlsx_relacao_externa")
            for rel in root:
                target = rel.get("Target", "")
                if ":" in target or "\\" in target or ".." in PurePosixPath(target).parts:
                    raise ValueError("xlsx_relacao_insegura")


@dataclass(frozen=True)
class CellEvidence:
    xml_values: dict[str, str]
    has_1900_epoch: bool


def raw_values(archive: ZipFile, path: str) -> dict[str, str]:
    values = {}
    last_row = 0
    last_column = 0
    with archive.open(path) as handle:
        events = iterparse(handle, events=("start", "end"), forbid_dtd=True)
        for event, element in events:
            if event == "start" and element.tag == NS + "row":
                row = int(element.attrib.get("r", last_row + 1))
                if not last_row < row <= MAX_ROWS:
                    raise ValueError("xlsx_linha_invalida")
                last_row, last_column = row, 0
            if event != "end":
                continue
            if element.tag == NS + "c":
                ref = element.attrib["r"]
                column, row = coordinate_from_string(ref)
                number = column_index_from_string(column)
                if row != last_row or not last_column < number <= MAX_COLS:
                    raise ValueError("xlsx_celula_invalida")
                last_column = number
                kind = element.get("t", "n")
                raw = element.findtext(NS + "v")
                if kind in ("n", "d") and raw:
                    values[ref] = ExcelNumber(raw) if kind == "n" else raw
                elif kind == "inlineStr" and not any(
                    child.text for child in element.iter(NS + "t")
                ):
                    values[ref] = ""
                element.clear()
            elif element.tag == NS + "row":
                element.clear()
    return values


def sheets(data: bytes):
    with ZipFile(BytesIO(data)) as archive:
        check_archive(archive)
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            for sheet in workbook.worksheets:
                values = raw_values(archive, sheet._worksheet_path)
                sheet.reset_dimensions()
                yield (
                    sheet.title,
                    sheet.iter_rows(),
                    CellEvidence(values, workbook.epoch == WINDOWS_EPOCH),
                )
        finally:
            workbook.close()


def cell_value(cell, evidence: CellEvidence, key: str) -> str | None:
    raw = evidence.xml_values.get(getattr(cell, "coordinate", ""))
    if cell.value is None:
        return "" if raw == "" else None
    if cell.data_type in ("f", "e"):
        return Unreadable(str(cell.value) if isinstance(cell.value, str) else "formula")
    value = str(cell.value)
    if key == "date" and raw is not None:
        if isinstance(raw, ExcelNumber) and cell.is_date:
            try:
                day = serial_date(Decimal(raw), epoch_1904=not evidence.has_1900_epoch)
            except InvalidOperation, ValueError:
                return Unreadable(raw)
            return Observed(day.isoformat(), raw)
        return raw
    return raw if raw is not None else value


# Rótulos não financeiros conhecidos: não criam incerteza sobre campos críticos ausentes.
OTHER_LABELS = frozenset(
    {
        "vencimento",
        "data vencimento",
        "data de vencimento",
        "dt vencimento",
        "descricao",
        "obs",
        "observacao",
        "observacoes",
        "historico",
        "banco",
        "agencia",
        "status",
        "situacao",
        "autenticacao",
        "codigo autenticacao",
        "item",
        "seq",
        "sequencia",
    }
)
CRITICAL = ("protocol", "date", "amount", "tax_id", "center", "copy")
ASSIGN_SHARE = 0.9
HOLD_SHARE = 0.25
TOTAL = re.compile(r"(?:sub)?totais?\b|soma\b")


def worksheet_headings(row) -> list[str | None] | None:
    """Cabeçalho reconhecido por aliases exatos. Rótulos repetidos são tratados por linha."""
    columns = [
        HEADINGS.get(norm.name(cell.value))
        if isinstance(cell.value, str) and cell.data_type != "f"
        else None
        for cell in row
    ]
    known = {column for column in columns if column}
    if sum(1 for column in columns if column) >= 3 and {"protocol", "date", "amount"} & known:
        return columns
    return None


def accepts(field: str, text: str, cell) -> bool:
    try:
        match field:
            case "protocol":
                norm.protocol(text)
            case "tax_id":
                norm.tax_id(text)
            case "center":
                norm.center(text)
            case "date":
                return bool(cell.is_date)
            case "amount":
                norm.amount(text)
            case "copy":
                norm.copy_number(text)
    except ValueError, ArithmeticError:
        return False
    return True


def infer_columns(columns, header, rows, numbers):
    """Campos críticos ausentes do cabeçalho, atribuídos somente por conteúdo estrutural.

    Atribui uma coluna sem alias quando quase todo o seu conteúdo tem o formato exato do
    campo e nenhuma outra coluna concorre. Se uma coluna sem alias puder conter um campo
    ausente e a atribuição não for demonstrada, o campo permanece ``Unreadable``.
    """
    width = max([len(columns), *(len(row) for _, row in rows)], default=0)
    unmapped = [
        index
        for index in range(width)
        if index >= len(columns) or not columns[index]
        if not (
            index < len(header)
            and isinstance(header[index].value, str)
            and norm.name(header[index].value) in OTHER_LABELS
        )
    ]
    present = {column for column in columns if column}
    assigned, uncertain = {}, set()
    texts = {}
    for index in unmapped:
        cells = [
            row[index]
            for _, row in rows
            if index < len(row) and row[index].value is not None
        ]
        texts[index] = [
            (str(cell_value(cell, numbers, "")), cell)
            for cell in cells
            if str(cell_value(cell, numbers, "")).strip()
        ]
    for field in CRITICAL:
        if field in present:
            continue
        shares = {}
        for index, items in texts.items():
            if items:
                shares[index] = sum(accepts(field, text, cell) for text, cell in items) / len(
                    items
                )
        strong = [index for index, share in shares.items() if share >= ASSIGN_SHARE]
        if len(strong) == 1 and field != "copy":
            assigned[field] = strong[0]
        elif strong or any(share >= HOLD_SHARE for share in shares.values()):
            uncertain.add(field)
    return assigned, uncertain


def joined(row) -> str:
    return " | ".join(str(cell.value) for cell in row if cell.value is not None)


def excel(data: bytes) -> Iterator[Record]:
    for title, rows, numbers in sheets(data):
        prefix = f"aba:{title}"
        occupied = [
            (number, row)
            for number, row in enumerate(rows, 1)
            if not all(cell.value is None for cell in row)
        ]
        if not occupied:
            yield gap(prefix, "xlsx", "aba_vazia", fragment="")
            continue
        blocks = []
        for number, row in occupied:
            labels = worksheet_headings(row)
            if labels is not None:
                blocks.append((number, row, labels, []))
            elif blocks:
                blocks[-1][3].append((number, row))
            else:
                yield gap(
                    f"{prefix}/linha:{number}",
                    "xlsx",
                    "linha_antes_do_cabecalho",
                    fragment=joined(row),
                )
        for header_row, header, labels, body in blocks:
            assigned, uncertain = infer_columns(labels, header, body, numbers)
            columns = list(labels)
            for field, index in assigned.items():
                columns.extend([None] * (index + 1 - len(columns)))
                columns[index] = field
            for number, row in body:
                position = f"{prefix}/linha:{number}"
                first = next((str(c.value) for c in row if c.value is not None), "")
                texts = [str(c.value) for c in row if c.value is not None]
                if (
                    TOTAL.match(norm.name(first))
                    and not any(norm.PROTO.search(t) or norm.TAX.search(t) for t in texts)
                    and not any(c.is_date for c in row)
                ):
                    yield gap(
                        position,
                        "xlsx",
                        "linha_total",
                        fragment=joined(row),
                        relevance="nao_financeiro",
                    )
                    continue
                collected: dict[str, list[str | None]] = {}
                for index, key in enumerate(columns):
                    if key:
                        collected.setdefault(key, []).append(
                            cell_value(row[index], numbers, key) if index < len(row) else None
                        )
                values = {}
                for key, found in collected.items():
                    if len(found) == 1:
                        values[key] = found[0]
                        continue
                    filled = {norm.name(str(v)) for v in found if v is not None and str(v) != ""}
                    equivalent = (
                        len(filled) == 1
                        and all(v is not None and str(v) != "" for v in found)
                        and not any(isinstance(v, Unreadable) for v in found)
                    )
                    values[key] = (
                        found[0]
                        if equivalent
                        else None
                        if not filled and not any(isinstance(v, Unreadable) for v in found)
                        else Unreadable("cabecalhos_concorrentes")
                    )
                extras = {
                    f"coluna:{index + 1}": cell_value(cell, numbers, "")
                    for index, cell in enumerate(row)
                    if cell.value is not None and (index >= len(columns) or not columns[index])
                }
                for key in uncertain:
                    if key not in values:
                        values[key] = Unreadable("coluna sem alias")
                values["header_row"] = str(header_row)
                if assigned:
                    values["inferred"] = ",".join(sorted(assigned))
                yield Record(position, "xlsx", values | extras)
