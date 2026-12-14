"""Leitura XLSX passiva, com inspeção da representação exata das células numéricas."""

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

from .normalize import ExcelNumber, Observed, Unreadable
from .parsers import Record, gap, headings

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
                serial = Decimal(raw)
                if (
                    not serial.is_finite()
                    or serial != serial.to_integral_value()
                    or serial <= 0
                    or evidence.has_1900_epoch
                    and serial == 60
                ):
                    return Unreadable(raw)
            except InvalidOperation:
                return Unreadable(raw)
            return Observed(value, raw)
        return raw
    return raw if raw is not None else value


def excel(data: bytes) -> Iterator[Record]:
    for title, rows, numbers in sheets(data):
        columns = None
        header_row = 0
        occupied = 0
        unmapped_header = False
        prefix = f"aba:{title}"
        for row_number, row in enumerate(rows, 1):
            if all(cell.value is None for cell in row):
                continue
            occupied += 1
            position = f"{prefix}/linha:{row_number}"
            labels = headings(cell.value if cell.data_type != "f" else None for cell in row)
            if labels is not None:
                columns, header_row = labels, row_number
                unmapped_header = any(
                    cell.value is not None and not label for cell, label in zip(row, labels)
                )
                continue
            if columns is None:
                yield gap(position, "xlsx", "linha_antes_do_cabecalho")
                continue
            values = {
                key: cell_value(row[index], numbers, key) if index < len(row) else None
                for index, key in enumerate(columns)
                if key
            }
            extras = {
                f"coluna:{index + 1}": cell_value(cell, numbers, "")
                for index, cell in enumerate(row)
                if cell.value is not None and (index >= len(columns) or not columns[index])
            }
            # Cabeçalho parcial pode esconder um campo crítico em uma coluna sem alias.
            if extras or unmapped_header:
                for key in ("protocol", "date", "amount", "tax_id", "center", "copy"):
                    if key not in values:
                        values[key] = Unreadable("coluna sem alias")
            values["header_row"] = str(header_row)
            yield Record(position, "xlsx", values | extras)
        if not occupied:
            yield gap(prefix, "xlsx", "aba_vazia")
