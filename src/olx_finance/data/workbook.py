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

from . import normalize as norm
from .normalize import ExcelNumber, Observed, Unreadable, serial_date
from .parsers import HEADINGS, OTHER_LABELS, Record, gap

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


def _integral(raw: str) -> bool:
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return False
    return number.is_finite() and number == number.to_integral_value()


def cell_value(cell, evidence: CellEvidence, key: str) -> str | None:
    raw = evidence.xml_values.get(getattr(cell, "coordinate", ""))
    if cell.value is None:
        return "" if raw == "" else None
    if cell.data_type in ("f", "e"):
        return Unreadable(str(cell.value) if isinstance(cell.value, str) else "formula")
    value = str(cell.value)
    if key in ("date", "issued_at") and raw is not None:
        # Coluna de data já demonstrada pelo cabeçalho: um número inteiro é o serial do Excel,
        # mesmo quando a célula não carrega formato de data.
        if isinstance(raw, ExcelNumber) and (cell.is_date or _integral(raw)):
            try:
                day = serial_date(Decimal(raw), epoch_1904=not evidence.has_1900_epoch)
            except InvalidOperation, ValueError:
                return Unreadable(raw)
            return Observed(day.isoformat(), raw)
        return raw
    return raw if raw is not None else value


CRITICAL = ("protocol", "date", "amount", "tax_id", "center", "copy")
TOTAL = frozenset(("total", "totais", "subtotal", "soma"))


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


def unassigned_fields(columns, metadata, header, rows):
    """Sem papel demonstrado para uma coluna ocupada, ausência não é comprovada."""
    known = {i for i, key in enumerate(columns) if key is not None} | metadata
    uncertain = any(
        cell.value is not None and i not in known
        for row in (header, *(row for _, row in rows))
        for i, cell in enumerate(row)
    )
    return set(CRITICAL).difference(columns) if uncertain else set()


def equivalent(key: str, values) -> bool:
    """Equivalência semântica demonstrada entre colunas concorrentes do mesmo campo."""
    convert = {
        "protocol": norm.protocol,
        "tax_id": norm.tax_id,
        "center": norm.center,
        "amount": norm.amount,
        "copy": norm.copy_number,
        "date": norm.payment_date,
        "issued_at": norm.payment_date,
        "name": norm.name,
    }.get(key)
    if convert is None:
        return False
    try:
        converted = {convert(str(value)) for value in values}
    except ValueError, ArithmeticError:
        return False
    return len(converted) == 1


def issued_column_as_copy(labels, body):
    """Coluna de emissão que só contém rótulos de via ("1ª via") é a coluna da via.

    Vale apenas sem outra coluna de via no cabeçalho e com todas as células preenchidas
    em texto de via; uma data de emissão real nunca é reinterpretada.
    """
    if "copy" in labels or labels.count("issued_at") != 1:
        return labels
    index = labels.index("issued_at")
    values = [
        row[index].value
        for _, row in body
        if index < len(row)
        and row[index].value is not None
        and not (isinstance(row[index].value, str) and norm.name(row[index].value) in TOTAL)
    ]
    if not values or not all(isinstance(value, str) for value in values):
        return labels
    try:
        for value in values:
            norm.copy_number(value)
    except ValueError:
        return labels
    return [*labels[:index], "copy", *labels[index + 1 :]]


def joined(row) -> str:
    return " | ".join(str(cell.value) for cell in row if cell.value is not None)


def is_total(filled, columns, numbers):
    if len(filled) != 2:
        return False
    (label_index, label), (amount_index, cell) = filled
    if (
        norm.name(str(label.value)) not in TOTAL
        or amount_index >= len(columns)
        or columns[amount_index] != "amount"
        or (label_index < len(columns) and columns[label_index] is not None)
        or cell.is_date
    ):
        return False
    value = cell_value(cell, numbers, "amount")
    if value is None or isinstance(value, Unreadable):
        return False
    try:
        norm.amount(value)
    except ValueError, ArithmeticError:
        return False
    return True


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
                    fields={
                        f"coluna:{index}": cell_value(cell, numbers, "")
                        for index, cell in enumerate(row, 1)
                        if cell.value is not None
                    },
                )
        for header_row, header, labels, body in blocks:
            labels = issued_column_as_copy(labels, body)
            metadata = {
                i
                for i, cell in enumerate(header)
                if isinstance(cell.value, str)
                and cell.data_type != "f"
                and norm.name(cell.value) in OTHER_LABELS
            }
            uncertain = unassigned_fields(labels, metadata, header, body)
            columns = list(labels)
            for number, row in body:
                position = f"{prefix}/linha:{number}"
                filled = [(i, c) for i, c in enumerate(row) if c.value is not None]
                # Rótulo exato seguido somente pelo total na coluna de valor conhecida.
                # Uma data, um fornecedor ou outra evidência nunca é descartada por formato.
                if is_total(filled, columns, numbers):
                    yield gap(
                        position,
                        "xlsx",
                        "linha_total",
                        fragment=joined(row),
                        relevance="nao_financeiro",
                    )
                    continue
                collected: dict[str, list[tuple[int, str | None]]] = {}
                for index, key in enumerate(columns):
                    if key:
                        collected.setdefault(key, []).append(
                            (
                                index,
                                cell_value(row[index], numbers, key) if index < len(row) else None,
                            )
                        )
                values = {}
                for key, cells in collected.items():
                    found = [value for _, value in cells]
                    if len(found) == 1:
                        values[key] = found[0]
                        continue
                    filled = [v for v in found if v is not None and str(v) != ""]
                    unreadable = any(isinstance(v, Unreadable) for v in found)
                    if not filled and not unreadable:
                        values[key] = None
                    elif len(filled) == len(found) and not unreadable and equivalent(key, filled):
                        values[key] = found[0]
                    else:
                        values[key] = Unreadable("cabecalhos_concorrentes")
                        values.update(
                            {f"campo:{key}:coluna:{index + 1}": value for index, value in cells}
                        )
                extras = {
                    (
                        f"metadado:coluna:{index + 1}"
                        if index in metadata
                        else f"coluna:{index + 1}"
                    ): cell_value(cell, numbers, "")
                    for index, cell in enumerate(row)
                    if cell.value is not None and (index >= len(columns) or not columns[index])
                }
                for key in uncertain:
                    if key not in values:
                        values[key] = Unreadable("coluna sem alias")
                values["header_row"] = str(header_row)
                yield Record(position, "xlsx", values | extras)
