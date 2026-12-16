"""Construção atômica e leitura de snapshots financeiros SQLite."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zipfile import BadZipFile

from defusedxml.common import DefusedXmlException
from lxml.etree import XMLSyntaxError
from openpyxl.utils.exceptions import InvalidFileException

from olx_finance.contracts.retrieval import (
    DataIssue,
    FieldFact,
    IssueKind,
    PaymentOccurrence,
    Quality,
    SourceRef,
    SourceState,
)

from . import documentary, fragments
from . import normalize as norm
from .catalog import catalog, requester_context
from .parsers import Record, gap, txt, xml
from .workbook import excel

SCHEMA_VERSION = 6
INGESTION_VERSION = "9"
EXCEPTION_INVENTORY_VERSION = "EVIDENCIAS-1.1"
MAX_FILE = 96 * 1024 * 1024
PARSERS = {".xml": xml, ".txt": txt, ".xlsx": excel}
DIRECTORIES = {"xml": ".xml", "txt": ".txt", "excel": ".xlsx"}
SOURCE_ERRORS = (
    OSError,
    ValueError,
    LookupError,
    BadZipFile,
    DefusedXmlException,
    XMLSyntaxError,
    InvalidFileException,
    OverflowError,
)

SCHEMA = """
CREATE TABLE metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
CREATE TABLE sources (
    file_id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('xml','txt','excel','catalog')),
    sha256 TEXT CHECK (sha256 IS NULL OR length(sha256)=64),
    bytes INTEGER CHECK (bytes IS NULL OR bytes>=0),
    CHECK ((sha256 IS NULL) = (bytes IS NULL))
) STRICT;
CREATE TABLE payments (
    candidate_id TEXT PRIMARY KEY,
    protocol TEXT UNIQUE,
    CHECK (protocol IS NULL OR protocol GLOB 'PAG-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]')
) STRICT;
CREATE TABLE occurrences (
    occurrence_id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES sources(file_id),
    position TEXT NOT NULL,
    layout TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('integra','recuperada_validada','quarentena')),
    parsing TEXT NOT NULL CHECK (parsing IN ('intact','recovered','gap','truncated')),
    candidate_id TEXT REFERENCES payments(candidate_id),
    protocol TEXT,
    supplier_id TEXT,
    supplier_name TEXT,
    payment_date TEXT,
    amount_cents INTEGER,
    cost_center TEXT,
    copy_number INTEGER CHECK (copy_number IN (1,2)),
    facts TEXT NOT NULL CHECK (json_valid(facts)),
    raw TEXT NOT NULL CHECK (json_valid(raw)),
    reason TEXT,
    relevance TEXT NOT NULL CHECK (
        relevance IN ('financeiro','auxiliar','lacuna','nao_financeiro')
    ),
    bounded INTEGER NOT NULL CHECK (bounded IN (0,1)),
    UNIQUE (file_id, position),
    CHECK (state='quarentena' OR candidate_id IS NOT NULL),
    CHECK (state!='quarentena' OR reason IS NOT NULL),
    CHECK (protocol IS NULL OR candidate_id IS NOT NULL),
    CHECK (protocol IS json_extract(facts,'$.protocol.value')),
    CHECK (supplier_id IS json_extract(facts,'$.supplier_id.value')),
    CHECK (supplier_name IS json_extract(facts,'$.supplier_name.value')),
    CHECK (payment_date IS json_extract(facts,'$.payment_date.value')),
    CHECK (amount_cents IS json_extract(facts,'$.amount_cents.value')),
    CHECK (cost_center IS json_extract(facts,'$.cost_center.value')),
    CHECK (copy_number IS json_extract(facts,'$.copy_number.value'))
) STRICT;
CREATE INDEX occurrence_candidate ON occurrences(candidate_id);
CREATE INDEX occurrence_protocol ON occurrences(protocol);
CREATE INDEX occurrence_supplier ON occurrences(supplier_id, payment_date, amount_cents);
CREATE INDEX occurrence_name ON occurrences(supplier_name);
CREATE INDEX occurrence_date ON occurrences(payment_date);
CREATE INDEX occurrence_amount ON occurrences(amount_cents);
CREATE INDEX occurrence_center ON occurrences(cost_center);
CREATE INDEX occurrence_gaps ON occurrences(reason) WHERE reason IS NOT NULL;
CREATE INDEX occurrence_fragments ON occurrences(relevance)
    WHERE parsing IN ('gap','truncated');
CREATE INDEX occurrence_aux ON occurrences(supplier_id, payment_date, amount_cents)
    WHERE protocol IS NULL AND candidate_id IS NOT NULL;
CREATE INDEX occurrence_aux_date_amount ON occurrences(payment_date, amount_cents)
    WHERE protocol IS NULL AND candidate_id IS NOT NULL;
CREATE TABLE fragment_hints (
    occurrence_id TEXT NOT NULL REFERENCES occurrences(occurrence_id),
    kind TEXT NOT NULL CHECK (kind IN ('protocol','tax_id','fragment_protocol','fragment_date')),
    value TEXT NOT NULL,
    PRIMARY KEY (occurrence_id, kind, value)
) STRICT;
CREATE INDEX fragment_hint_value ON fragment_hints(kind, value);
CREATE TRIGGER occurrence_protocol_consistency BEFORE INSERT ON occurrences
WHEN NEW.candidate_id IS NOT NULL AND NEW.protocol IS NOT
    (SELECT protocol FROM payments WHERE candidate_id=NEW.candidate_id)
BEGIN SELECT RAISE(ABORT, 'protocolo divergente'); END;
CREATE TABLE issues (
    issue_id TEXT PRIMARY KEY,
    candidate_id TEXT REFERENCES payments(candidate_id),
    occurrence_id TEXT REFERENCES occurrences(occurrence_id),
    file_id TEXT REFERENCES sources(file_id),
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    code TEXT NOT NULL
) STRICT;
CREATE INDEX issue_occurrence ON issues(occurrence_id);
CREATE INDEX issue_candidate ON issues(candidate_id);
CREATE VIEW quarantine AS
SELECT o.occurrence_id,o.candidate_id,o.file_id,o.position,o.parsing,o.reason,o.protocol,
       o.supplier_id,o.supplier_name,o.payment_date,o.amount_cents,o.cost_center,o.copy_number,o.facts
FROM occurrences o WHERE o.state='quarentena';
CREATE TABLE catalog (
    file_id TEXT NOT NULL REFERENCES sources(file_id),
    position TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    PRIMARY KEY (file_id, position)
) STRICT;
CREATE TABLE centers (
    center TEXT NOT NULL,
    department TEXT NOT NULL,
    PRIMARY KEY (center, department)
) STRICT;
CREATE TABLE supplier_aliases (
    alias TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    PRIMARY KEY (alias, supplier_id)
) STRICT;
CREATE INDEX supplier_aliases_id ON supplier_aliases(supplier_id);
CREATE TABLE requester_keys (
    channel_key TEXT NOT NULL CHECK (channel_key IN ('email','slack')),
    sender TEXT NOT NULL,
    requester_id TEXT NOT NULL,
    department TEXT NOT NULL,
    PRIMARY KEY (channel_key, sender, requester_id, department)
) STRICT;
"""


def packed(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def opaque(prefix: str, *parts: str) -> str:
    return prefix + "-" + hashlib.sha256(packed(parts).encode()).hexdigest()


def source_ref(file_id, position, state):
    return SourceRef(file_id=file_id, position=position, state=state)


def add_issue(
    db, kind, code, *, source=None, candidate=None, occurrence=None, fields=(), protocol=None
):
    issue = DataIssue(
        issue_id=opaque(
            "is",
            kind,
            code,
            occurrence or "",
            candidate or "",
            source.file_id if source else "",
            source.position if source else "",
            *fields,
        ),
        kind=kind,
        source=source,
        scope=f"protocolo:{protocol}" if protocol else None,
        affected_fields=tuple(fields),
    )
    db.execute(
        "INSERT INTO issues VALUES (?,?,?,?,?,?)",
        (
            issue.issue_id,
            candidate,
            occurrence,
            source.file_id if source else None,
            issue.model_dump_json(),
            code,
        ),
    )


def add_record(
    db,
    file_id,
    record: Record,
    centers: set[str],
    catalog_available: bool,
    *,
    block_ambiguous: bool = False,
):
    raw = record.fields
    state = {
        "intact": SourceState.INTACT,
        "recovered": SourceState.RECOVERED_VALIDATED,
        "gap": SourceState.QUARANTINED,
        "truncated": SourceState.QUARANTINED,
    }[record.state]
    missing = {
        "gap": Quality.PARSE_FAILED,
        "truncated": Quality.UNKNOWN_TRUNCATED,
    }.get(record.state, Quality.ORIGINAL_ABSENT)

    def valid_center(value):
        value = norm.center(value)
        if value not in centers:
            raise ValueError("centro_sem_cadastro_univoco")
        return value

    center_raw = raw.get("center")
    if center_raw and not catalog_available:
        center_raw = norm.Unreadable(center_raw)
    fields = {
        "protocol": norm.fact(
            str, raw.get("protocol"), norm.protocol, "protocolo_canonico", missing=missing
        ),
        "supplier_id": norm.fact(
            str, raw.get("tax_id"), norm.tax_id, "cnpj_digitos", missing=missing
        ),
        "supplier_name": norm.fact(
            str, raw.get("name"), norm.name, "nome_normalizado", missing=missing
        ),
        "payment_date": norm.fact(
            date,
            raw.get("date"),
            lambda value: norm.payment_date(
                value, century=record.century, block_ambiguous=block_ambiguous
            ),
            "data_civil_ano_curto_seculo_2000"
            if record.century and re.search(r"[/.-][0-9]{2}\s*$", str(raw.get("date") or ""))
            else "data_civil",
            missing=missing,
        ),
        "amount_cents": norm.fact(
            int,
            raw.get("amount"),
            norm.fixed_amount if record.layout.startswith("txt_fixed:") else norm.amount,
            "centavos_layout" if record.layout.startswith("txt_fixed:") else "reais_para_centavos",
            missing=missing,
        ),
        "cost_center": norm.fact(
            str, center_raw, valid_center, "centro_cadastrado", missing=missing
        ),
        "copy_number": norm.fact(
            int, raw.get("copy"), norm.copy_number, "via_declarada", missing=missing
        ),
    }
    if fields["supplier_id"].quality == Quality.INVALID and fields["supplier_id"].original:
        # Somente defeito tipográfico (espaço interno, letra O por zero); nenhum dígito é inferido.
        try:
            fields["supplier_id"] = FieldFact[str](
                quality=Quality.PRESENT,
                value=norm.repaired_tax_id(fields["supplier_id"].original),
                original=fields["supplier_id"].original,
                transformation="cnpj_reparado_tipografia",
            )
        except ValueError:
            pass
    if record.implicit_copy:
        fields["copy_number"] = FieldFact[int](
            quality=Quality.PRESENT, value=1, transformation="original_implicito_layout"
        )
    elif "copy_original" in raw and fields["copy_number"].quality == Quality.PRESENT:
        fields["copy_number"] = FieldFact[int](
            quality=Quality.PRESENT,
            value=fields["copy_number"].value,
            original=raw["copy_original"],
            transformation="indicador_segunda_via_xml_v1",
        )
    occurrence_id = opaque("oc", file_id, record.position)
    protocol = fields["protocol"].value
    candidate = None
    reason = record.reason
    contextual_gap = (
        record.state == "gap"
        and record.bounded
        and record.layout == "xml_v2"
        and fields["protocol"].quality == Quality.ORIGINAL_EMPTY
        and fields["payment_date"].quality == Quality.PRESENT
        and fields["amount_cents"].quality == Quality.PRESENT
    )
    if protocol or state != SourceState.QUARANTINED or contextual_gap:
        candidate = opaque("pg", protocol) if protocol else opaque("aux", occurrence_id)
        db.execute("INSERT OR IGNORE INTO payments VALUES (?,?)", (candidate, protocol))
        if protocol is None:
            reason = reason or "protocolo_nao_verificado"
            state = SourceState.QUARANTINED
    gapped = record.state in ("gap", "truncated")
    bounded = record.bounded or not gapped
    if not gapped:
        relevance = "financeiro" if protocol else "auxiliar"
    elif record.reason in fragments.NEUTRAL_REASONS:
        relevance = fragments.NON_FINANCIAL
    else:
        relevance = fragments.GAP
    db.execute(
        "INSERT INTO occurrences VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            occurrence_id,
            file_id,
            record.position,
            record.layout,
            state,
            record.state,
            candidate,
            *(
                item.value.isoformat() if isinstance(item.value, date) else item.value
                for item in fields.values()
            ),
            packed({key: item.model_dump(mode="json") for key, item in fields.items()}),
            packed(
                {key: getattr(value, "original", value) for key, value in raw.items()}
                | ({"fragmento": record.fragment} if record.fragment is not None else {})
            ),
            reason,
            relevance,
            int(bounded),
        ),
    )
    # Só há rastros nos campos de identidade definidos pelo parser, e seu uso
    # é sempre positivo, mesmo quando outro valor parece um identificador.
    traces = set(
        fragments.identity_traces(
            fields["protocol"].original if not protocol else None,
            fields["supplier_id"].original if not fields["supplier_id"].value else None,
            xml_duplicate=(
                record.layout == "xml_v1" and fields["protocol"].quality == Quality.PARSE_FAILED
            ),
        )
    )
    for key, value in raw.items():
        if isinstance(value, str) and not isinstance(value, norm.Unreadable):
            if key.startswith("campo:protocol:coluna:"):
                traces.update(fragments.identity_traces(value, None))
            elif key.startswith("campo:tax_id:coluna:"):
                traces.update(fragments.identity_traces(None, value))
    if (
        (record.layout == "xlsx" or record.layout.startswith("txt_semicolon:"))
        and not protocol
        and fields["protocol"].quality == Quality.PARSE_FAILED
    ):
        for key, value in raw.items():
            if (
                key.startswith("coluna:")
                and isinstance(value, str)
                and not isinstance(value, norm.Unreadable)
            ):
                try:
                    traces.add(("protocol", norm.protocol(value)))
                except ValueError:
                    pass
    if record.fragment and not protocol and relevance == fragments.GAP:
        fragment = record.fragment
        has_contextual_facts = any(
            fields[field].value is not None
            for field in ("supplier_id", "payment_date", "amount_cents")
        )
        hints = fragments.fragment_observations(
            fragment,
            structural_date=record.layout == "xml"
            and (
                fragment.lstrip().startswith("<Registro")
                or record.position.casefold().endswith(("@data", "@datapagamento"))
            ),
        )
        traces.update(
            (kind, value)
            for kind, value in hints
            if kind == "fragment_protocol" or not has_contextual_facts
        )
    db.executemany(
        "INSERT INTO fragment_hints VALUES (?,?,?)",
        ((occurrence_id, kind, value) for kind, value in sorted(traces)),
    )
    ref = source_ref(file_id, record.position, state)
    issue_protocol = protocol if bounded else None
    if (
        issue_protocol is None
        and record.state in ("intact", "recovered")
        and record.layout == "xml_v1"
        and fields["protocol"].quality == Quality.PARSE_FAILED
        and not any(key.startswith(("xml_atributo:", "xml_filho:", "xml_texto:")) for key in raw)
    ):
        issue_protocol = fragments.verified_xml_protocol(fields["protocol"].original)
    if record.reason:
        add_issue(
            db,
            IssueKind.UNPARSED_FRAGMENT,
            record.reason,
            source=ref,
            candidate=candidate,
            occurrence=occurrence_id,
            protocol=issue_protocol,
            fields=tuple(fields),
        )
    defective = [
        key
        for key, item in fields.items()
        if item.quality in (Quality.INVALID, Quality.PARSE_FAILED)
        or (
            key in {"protocol", "supplier_id", "payment_date", "amount_cents", "copy_number"}
            and item.quality != Quality.PRESENT
        )
    ]
    if defective and not record.reason:
        add_issue(
            db,
            IssueKind.INVALID_FIELD,
            reason or "qualidade_campo",
            source=ref,
            candidate=candidate,
            occurrence=occurrence_id,
            protocol=issue_protocol,
            fields=tuple(defective),
        )
    if fields["supplier_id"].value and fields["supplier_name"].value:
        db.execute(
            "INSERT OR IGNORE INTO supplier_aliases VALUES (?,?)",
            (fields["supplier_name"].value, fields["supplier_id"].value),
        )


def add_catalog(db, file_id, data):
    for row in catalog(data):
        if row.values is None:
            add_issue(
                db,
                IssueKind.INVALID_FIELD,
                "cadastro_nao_validado",
                source=source_ref(file_id, row.position, SourceState.QUARANTINED),
            )
            continue
        values = row.values
        db.execute(
            "INSERT INTO catalog VALUES (?,?,?,?)",
            (file_id, row.position, row.kind, packed(values)),
        )
        if row.kind == "centers":
            db.execute(
                "INSERT OR IGNORE INTO centers VALUES (?,?)",
                (values["center"], values["department"]),
            )
        elif row.kind == "suppliers":
            aliases = {norm.name(values.get(key, "")) for key in ("name", "alias")} - {""}
            db.executemany(
                "INSERT OR IGNORE INTO supplier_aliases VALUES (?,?)",
                ((alias, values["tax_id"]) for alias in aliases),
            )
        else:
            db.executemany(
                "INSERT OR IGNORE INTO requester_keys VALUES (?,?,?,?)",
                (
                    (key, values[key], values["requester"], values["department"])
                    for key in ("email", "slack")
                    if key in values
                ),
            )


def paths(root: Path):
    catalog_path = root / "centros_de_custo.xlsx"
    yield "catalog", catalog_path, ".xlsx"
    for kind, extension in DIRECTORIES.items():
        directory = root / "comprovantes" / kind
        if directory.is_symlink() or not directory.is_dir():
            yield kind, directory, extension
            continue
        entries = sorted(path for path in directory.iterdir() if not path.name.startswith("."))
        for path in entries or [directory]:
            yield kind, path, extension


def inventory_source(db, root, kind, path, extension, encodings):
    rel = path.relative_to(root).as_posix()
    file_id = opaque("ar", rel)
    data = None
    failure = None
    try:
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p.is_relative_to(root)):
            raise ValueError("origem_simbolica")
        with path.open("rb") as handle:
            data = handle.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            data = None
            failure = "origem_excessiva"
    except OSError, ValueError:
        failure = "origem_indisponivel"
    digest = hashlib.sha256(data).hexdigest() if data is not None else None
    db.execute(
        "INSERT INTO sources VALUES (?,?,?,?,?)",
        (file_id, rel, kind, digest, len(data) if data is not None else None),
    )
    ref = source_ref(file_id, "arquivo", SourceState.QUARANTINED)
    if failure:
        add_issue(db, IssueKind.SOURCE_UNAVAILABLE, failure, source=ref)
        return
    if path.suffix.casefold() != extension:
        add_issue(db, IssueKind.SOURCE_UNAVAILABLE, "extensao_inesperada", source=ref)
        return
    if kind != "catalog":
        db.execute("SAVEPOINT documento")
        try:
            documentary.insert(db, file_id, kind, data, encodings.get(rel))
        except SOURCE_ERRORS as error:
            db.execute("ROLLBACK TO documento")
            add_issue(
                db, IssueKind.SOURCE_UNAVAILABLE, "documento:" + type(error).__name__, source=ref
            )
        finally:
            db.execute("RELEASE documento")
    db.execute("SAVEPOINT arquivo")
    try:
        if kind == "catalog":
            add_catalog(db, file_id, data)
        else:
            centers = {
                row[0]
                for row in db.execute(
                    "SELECT center FROM centers GROUP BY center HAVING count(*)=1"
                )
            }
            records = (
                txt(data, encoding=encodings.get(rel))
                if kind == "txt"
                else PARSERS[extension](data)
            )
            records = list(records)
            ambiguous = undetermined_convention(records)
            count = 0
            for record in records:
                add_record(db, file_id, record, centers, bool(centers), block_ambiguous=ambiguous)
                count += 1
            if not count:
                add_record(
                    db, file_id, gap("arquivo", kind, "sem_registros"), centers, bool(centers)
                )
    except SOURCE_ERRORS as error:
        db.execute("ROLLBACK TO arquivo")
        add_issue(db, IssueKind.SOURCE_UNAVAILABLE, type(error).__name__, source=ref)
    finally:
        db.execute("RELEASE arquivo")


RECURRING_MONTH_FIRST = 3


def undetermined_convention(records) -> bool:
    """Convenção dia/mês indeterminada no arquivo, por critério determinístico.

    Uma anomalia isolada (menos de ``RECURRING_MONTH_FIRST`` datas que só são válidas como
    mês/dia, sem prova de dia/mês) não altera a convenção documentada. É indeterminada se
    o arquivo prova as duas ordens ou se a evidência de mês/dia é recorrente.
    """
    day_first = month_first = 0
    for record in records:
        parts = norm.separated_parts(str(record.fields.get("date") or ""))
        if parts:
            first, second = parts
            day_first += first > 12 >= second
            month_first += second > 12 >= first
    return bool(month_first) and (bool(day_first) or month_first >= RECURRING_MONTH_FIRST)


def conflicts(db):
    columns = ("supplier_id", "payment_date", "amount_cents", "cost_center")
    counts = ",".join(f"count(DISTINCT {column})" for column in columns)
    having = " OR ".join(f"count(DISTINCT {column})>1" for column in columns)
    for candidate, protocol, *totals in db.execute(
        f"SELECT candidate_id,protocol,{counts} FROM occurrences WHERE protocol IS NOT NULL "
        f"GROUP BY candidate_id HAVING {having}"
    ):
        fields = tuple(column for column, total in zip(columns, totals) if total > 1)
        add_issue(
            db,
            IssueKind.MATERIAL_CONFLICT,
            "valores_divergentes",
            candidate=candidate,
            protocol=protocol,
            fields=fields,
        )


def check_integrity(db):
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("integridade_financeira")


def build(root: Path, destination: Path, *, encodings: dict[str, str] | None = None) -> str:
    """Publica por link atômico. Um destino existente aceita apenas replay idêntico."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("raiz_financeira_invalida")
    if destination.is_symlink():
        raise ValueError("destino_simbolico")
    destination = destination.resolve()
    encodings = encodings or {}
    if set(encodings.values()) - {"utf-8", "utf-8-sig", "cp1252", "latin-1", "utf-16"}:
        raise ValueError("codificacao_nao_suportada")
    fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".financeiro-")
    os.close(fd)
    try:
        db = sqlite3.connect(temporary)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=DELETE")
            db.executescript(SCHEMA + documentary.SCHEMA)
            with db:
                for kind, path, extension in paths(root):
                    inventory_source(db, root, kind, path, extension, encodings)
                if db.execute(
                    "SELECT 1 FROM sources s WHERE s.kind!='catalog' AND "
                    "NOT EXISTS (SELECT 1 FROM occurrences o WHERE o.file_id=s.file_id) AND "
                    "NOT EXISTS (SELECT 1 FROM issues i WHERE i.file_id=s.file_id) LIMIT 1"
                ).fetchone():
                    raise ValueError("fonte_sem_contabilizacao")
                if db.execute(
                    """SELECT 1 FROM occurrences o WHERE o.protocol IS NULL
                       AND o.relevance!='nao_financeiro' AND NOT EXISTS
                       (SELECT 1 FROM issues i WHERE i.occurrence_id=o.occurrence_id) LIMIT 1"""
                ).fetchone():
                    raise ValueError("ocorrencia_sem_contabilizacao")
                conflicts(db)
                manifest = db.execute(
                    "SELECT path,kind,sha256,bytes FROM sources ORDER BY path"
                ).fetchall()
                unavailable = db.execute(
                    "SELECT file_id,code FROM issues WHERE occurrence_id IS NULL "
                    "AND json_extract(payload,'$.kind')=? ORDER BY file_id,code",
                    (IssueKind.SOURCE_UNAVAILABLE,),
                ).fetchall()
                snapshot = opaque(
                    "snap",
                    str(SCHEMA_VERSION),
                    INGESTION_VERSION,
                    EXCEPTION_INVENTORY_VERSION,
                    packed(encodings),
                    packed(manifest),
                    packed(unavailable),
                )
                db.executemany(
                    "INSERT INTO metadata VALUES (?,?)",
                    (
                        ("schema", str(SCHEMA_VERSION)),
                        ("ingestion", INGESTION_VERSION),
                        ("exception_inventory", EXCEPTION_INVENTORY_VERSION),
                        ("snapshot", snapshot),
                    ),
                )
            check_integrity(db)
        finally:
            db.close()
        os.chmod(temporary, 0o400)
        try:
            os.link(temporary, destination)
        except FileExistsError:
            with FinancialStore(destination).read() as existing:
                check_integrity(existing)
                if snapshot_id(existing) != snapshot:
                    raise ValueError("destino_com_outro_snapshot") from None
        return snapshot
    finally:
        Path(temporary).unlink(missing_ok=True)


def snapshot_id(db) -> str:
    row = db.execute("SELECT value FROM metadata WHERE key='snapshot'").fetchone()
    if row is None:
        raise ValueError("snapshot_ausente")
    return row[0]


class FinancialStore:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.expected_snapshot: str | None = None

    @contextmanager
    def read(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN")
            versions = dict(
                db.execute(
                    "SELECT key,value FROM metadata "
                    "WHERE key IN ('schema','ingestion','exception_inventory')"
                )
            )
            if versions != {
                "schema": str(SCHEMA_VERSION),
                "ingestion": INGESTION_VERSION,
                "exception_inventory": EXCEPTION_INVENTORY_VERSION,
            }:
                raise ValueError("versao_financeira_incompativel")
            if self.expected_snapshot is not None and snapshot_id(db) != self.expected_snapshot:
                raise ValueError("snapshot financeiro alterado")
            yield db
        finally:
            db.close()

    def snapshot(self) -> str:
        with self.read() as db:
            return snapshot_id(db)

    def origin_path(self, file_id: str) -> str | None:
        with self.read() as db:
            row = db.execute("SELECT path FROM sources WHERE file_id=?", (file_id,)).fetchone()
            return row[0] if row else None

    def center_departments(self, center: str) -> tuple[str, ...]:
        with self.read() as db:
            return tuple(
                row[0]
                for row in db.execute(
                    "SELECT department FROM centers WHERE center=? ORDER BY department", (center,)
                )
            )

    def supplier_defaults(self, supplier_id: str) -> tuple[tuple[str, str | None], ...]:
        """Fatos cadastrais por posição, preservando lacunas e divergências para R1."""
        with self.read() as db:
            return tuple(
                db.execute(
                    "SELECT position,json_extract(payload,'$.center') FROM catalog "
                    "WHERE kind='suppliers' AND json_extract(payload,'$.tax_id')=? ORDER BY position",
                    (supplier_id,),
                )
            )

    def occurrence_metadata(self, occurrence_id: str) -> dict | None:
        """Metadados internos sem conta, código de barras ou autenticação."""
        with self.read() as db:
            row = db.execute(
                "SELECT layout,json_extract(raw,'$.issued_at'),json_extract(raw,'$.name') "
                "FROM occurrences WHERE occurrence_id=?",
                (occurrence_id,),
            ).fetchone()
        return (
            dict(zip(("layout", "issued_at_original", "supplier_name_original"), row))
            if row
            else None
        )

    def requester(self, channel, sender, reference: datetime, *, conflicting=False):
        with self.read() as db:
            return requester_context(db, channel, sender, reference, conflicting=conflicting)


def decode_occurrence(row) -> PaymentOccurrence:
    occurrence_id, file_id, position, state, payload = row
    return PaymentOccurrence.model_validate_json(
        packed(
            {
                "occurrence_id": occurrence_id,
                "source": {"file_id": file_id, "position": position, "state": state},
                **{
                    key: value
                    for key, value in json.loads(payload).items()
                    if key != "supplier_name"
                },
            }
        )
    )
