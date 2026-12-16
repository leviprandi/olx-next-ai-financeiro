"""Indexação lexical de origens e contraprova interna. Hits nunca são fatos financeiros."""

import codecs
import hashlib
import json
import re
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass

from lxml import etree

from olx_finance.contracts.retrieval import (
    CoverageRecord,
    CoverageStatus,
    DataIssue,
    IssueKind,
    QueryParameter,
    RetrievalResult,
    SourceRef,
    SourceState,
)

from . import normalize as norm
from .parsers import XML_DECL, XML_ENCODING, XML_RECORDS, recover_xml, strict_xml, text_encoding
from .workbook import cell_value, sheets, worksheet_headings

VERSION = "documental-1.1"
SCHEMA = """
CREATE TABLE document_units (
    unit_id INTEGER PRIMARY KEY, file_id TEXT NOT NULL REFERENCES sources(file_id),
    locator TEXT NOT NULL, original TEXT NOT NULL, context TEXT NOT NULL,
    UNIQUE(file_id, locator)
) STRICT;
CREATE VIRTUAL TABLE document_search USING fts5(keys, tokenize='unicode61');
"""
DATE_OR_AMOUNT = re.compile(
    r"(?<!\w)(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|"
    r"[+-]?\d{1,3}(?:\.\d{3})+,\d{1,2}|[+-]?\d{1,18}(?:[.,]\d{1,2})?)(?!\w)"
)
LEXEME = re.compile(r"[a-z0-9]+")
FIXED = re.compile(r"(?m)^\d{8}[+-]\d{12}\d{14}[^\r\n]{50,}$")


def word_sequence(text):
    return " ".join(LEXEME.findall(norm.name(text)))


def amount_keys(cents):
    magnitude = str(abs(cents))
    return "v" + magnitude, ("nv" if cents < 0 else "pv") + magnitude


def protocol_key(literal):
    return "p" + re.sub(r"\W", "", literal).lower()


def indexed(text):
    keys = [word_sequence(text)]
    for pattern, convert, prefix in (
        (norm.PROTO, norm.protocol, "p"),
        (norm.TAX, norm.tax_id, "c"),
        (norm.CENTER, norm.center, "x"),
    ):
        keys.extend(
            prefix + re.sub(r"\W", "", convert(match[0])).lower()
            for match in pattern.finditer(text)
        )
    for match in DATE_OR_AMOUNT.finditer(text):
        literal = match[0]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}", literal):
            try:
                day = norm.payment_date(literal, century=2000)
            except ValueError:
                continue
            keys.append("d" + day.strftime("%Y%m%d"))
        elif len(literal.lstrip("+-0")) <= 12:
            try:
                keys.extend(amount_keys(norm.amount(literal)))
            except ValueError:
                continue
    # O layout fixo conserva centavos, não reais. A pista ainda não certifica o papel.
    for match in FIXED.finditer(text):
        value = match[0]
        keys.extend(("d" + value[:8], "v" + str(abs(int(value[8:21]))), "c" + value[21:35]))
    return " ".join(keys)


def _xml_text(data):
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    declaration = XML_DECL.match(data[:512].decode("latin-1"))
    encoding = XML_ENCODING.get(declaration[1].lower()) if declaration else "utf-8-sig"
    if encoding is None:
        raise ValueError("codificação documental XML não reconhecida")
    return data.decode(encoding)


def _xml_units(data):
    try:
        root = strict_xml(data)
    except etree.XMLSyntaxError:
        text = _xml_text(data)
        cursor = 0
        boundaries = set()
        for record in recover_xml(data):
            match = re.match(r"caracteres:(\d+)-(\d+|fim)$", record.position)
            if match:
                boundaries.add((int(match[1]), len(text) if match[2] == "fim" else int(match[2])))
        for start, end in sorted(boundaries):
            if start < cursor:  # a unidade maior já conserva a região sobreposta
                continue
            if start > cursor and text[cursor:start].strip():
                yield f"documento:{cursor}-{start}", text[cursor:start], "XML sem mapa"
            yield f"caracteres:{start}-{end}", text[start:end], "XML com recuperação léxica"
            cursor = end
        if text[cursor:].strip():
            yield f"documento:{cursor}-{len(text)}", text[cursor:], "XML sem mapa"
        return

    def raw(node):
        return etree.tostring(node, encoding="unicode", with_tail=False)

    def walk(node, locator):
        if not isinstance(node.tag, str):
            yield locator, raw(node), "XML sem significado financeiro validado"
            return
        tag = etree.QName(node).localname
        children = [(i, child) for i, child in enumerate(node, 1) if isinstance(child.tag, str)]
        recognized = tag in XML_RECORDS
        leaf_group = not children or (
            all(not len(child) for _, child in children)
            and not any(etree.QName(child).localname in XML_RECORDS for _, child in children)
        )
        if recognized or leaf_group:
            yield locator, raw(node), str(node.tag)
            if not recognized:
                return
            # Elementos com fronteira própria dentro de registros não são descartados.
            children = [
                (i, child)
                for i, child in children
                if any(
                    isinstance(desc.tag, str) and etree.QName(desc).localname in XML_RECORDS
                    for desc in child.iter()
                )
            ]
        else:
            attrs = [f"{key}={value}" for key, value in node.attrib.items()]
            direct = "".join(part for part in (node.text, *(child.tail for child in node)) if part)
            if attrs or direct.strip():
                yield locator, "\n".join((*attrs, direct)), str(node.tag)
        for i, child in children:
            yield from walk(child, f"{locator}/{i}")

    yield from walk(root, "elemento:1")


def units(kind, data, encoding):
    if kind == "txt":
        original = data.decode(encoding) if encoding else text_encoding(data)[0]
        for number, line in enumerate(original.splitlines(keepends=True), 1):
            if line.strip():
                yield f"linha:{number}", line, ""
    elif kind == "xml":
        yield from _xml_units(data)
    else:
        for name, rows, numeric_evidence in sheets(data):
            header = ""
            for number, row in enumerate(rows, 1):
                cells = []
                for cell in row:
                    if cell.value is not None:
                        raw = cell_value(cell, numeric_evidence, "")
                        cells.append(f"{cell.coordinate}\t{str(cell.value)}\t{raw}")
                if not cells:
                    continue
                if worksheet_headings(row):
                    header = " | ".join(cells)
                yield f"aba:{name}/linha:{number}", "\n".join(cells), header


def insert(db, file_id, kind, data, encoding):
    for locator, original, context in units(kind, data, encoding):
        unit = db.execute(
            "INSERT INTO document_units(file_id,locator,original,context) VALUES (?,?,?,?)",
            (file_id, locator, original, context),
        ).lastrowid
        db.execute(
            "INSERT INTO document_search(rowid,keys) VALUES (?,?)", (unit, indexed(original))
        )


@dataclass(frozen=True)
class Targets:
    protocols: frozenset[str]
    suppliers: frozenset[str]
    tax_ids: frozenset[str]
    amounts: frozenset[int]
    dates: frozenset

    def keys(self):
        return {
            **{protocol_key(item): "protocolo" for item in self.protocols},
            **{word_sequence(item): "fornecedor" for item in self.suppliers if word_sequence(item)},
            **{"c" + item: "cnpj" for item in self.tax_ids},
            **{"v" + str(abs(item)): "valor" for item in self.amounts},
            **{"d" + item.strftime("%Y%m%d"): "data" for item in self.dates},
        }


def make_targets(db, criteria, candidates):
    protocols, suppliers, taxes, amounts, dates = set(), set(), set(), set(), set()
    for candidate in candidates:
        if not candidate.protocol:
            continue
        protocols.add(candidate.protocol)
        for via in candidate.occurrences:
            if via.supplier_id.value:
                taxes.add(via.supplier_id.value)
            if via.payment_date.value:
                dates.add(via.payment_date.value)
            if via.amount_cents.value is not None:
                amounts.add(via.amount_cents.value)
    for criterion in criteria:
        match criterion.column:
            case "protocol":
                protocols.update(criterion.values)
            case "supplier_name":
                suppliers.update(criterion.values)
                taxes.update(criterion.equivalent_ids)
            case "supplier_id":
                taxes.update(criterion.values)
            case "amount_cents":
                amounts.update((value.lower + value.upper) // 2 for value in criterion.values)
            case "payment_date":
                dates.update(
                    value.lower for value in criterion.values if value.lower == value.upper
                )
    if taxes:
        suppliers.update(
            row[0]
            for row in db.execute(
                "SELECT alias FROM supplier_aliases WHERE supplier_id IN "
                "(SELECT value FROM json_each(?))",
                (json_list(taxes),),
            )
        )
    return Targets(*(frozenset(items) for items in (protocols, suppliers, taxes, amounts, dates)))


def make_groups(db, criteria, candidates):
    """Grupos coerentes de pistas: um por pagamento recuperado e um do pedido.

    Atributos de pagamentos distintos não se combinam entre si: fornecedor de um e
    data ou valor de outro não formam relação. O último grupo reúne as pistas do pedido.
    """
    aliases = {}

    def names(taxes):
        found = set()
        for tax in taxes:
            if tax not in aliases:
                aliases[tax] = {
                    row[0]
                    for row in db.execute(
                        "SELECT alias FROM supplier_aliases WHERE supplier_id=?", (tax,)
                    )
                }
            found |= aliases[tax]
        return found

    groups = []
    for candidate in candidates:
        if not candidate.protocol:
            continue
        taxes = {v.supplier_id.value for v in candidate.occurrences if v.supplier_id.value}
        dates = {v.payment_date.value for v in candidate.occurrences if v.payment_date.value}
        amounts = {
            v.amount_cents.value for v in candidate.occurrences if v.amount_cents.value is not None
        }
        groups.append(
            Targets(frozenset(), frozenset(names(taxes)), *map(frozenset, (taxes, amounts, dates)))
        )
    requested = make_targets(db, criteria, ())
    groups.append(
        Targets(
            requested.protocols,
            frozenset(requested.suppliers | names(requested.tax_ids)),
            requested.tax_ids,
            requested.amounts,
            requested.dates,
        )
    )
    return tuple(groups)


def json_list(items):
    return json.dumps(sorted(items))


def lookup(db, targets, *, fields=None, expand=False):
    """Leitura por OR parametrizado. Um hit literal não classifica significado nem vínculo."""
    keys = {
        key: field for key, field in targets.keys().items() if fields is None or field in fields
    }
    if expand:
        keys.update(expanded_names(targets, fields))
    if not keys:
        return ()
    # O índice usa apenas termos alfanuméricos controlados pelo backend.
    terms = sorted(keys)
    hits = {}
    for offset in range(0, len(terms), 128):
        query = " OR ".join('"' + key + '"' for key in terms[offset : offset + 128])
        for row in db.execute(
            """
            SELECT u.file_id,u.locator,document_search.keys,o.occurrence_id,o.candidate_id,
                   o.protocol,o.supplier_id,o.supplier_name,o.amount_cents,o.payment_date,o.cost_center
            FROM document_search JOIN document_units u ON u.unit_id=document_search.rowid
            LEFT JOIN occurrences o ON o.file_id=u.file_id AND o.position=u.locator
            WHERE document_search MATCH ?
            """,
            (query,),
        ):
            hits[row[:2]] = row
    return tuple(row for _, row in sorted(hits.items()))


def expanded_names(targets, fields):
    if fields is None or "fornecedor" in fields:
        return {
            words[0]: "fornecedor"
            for name in targets.suppliers
            if len(words := word_sequence(name).split()) > 1 and len(words[0]) >= 5
        }
    return {}


def collect(db, targets, *, fields=None, already_covered=(), expand=False, groups=None):
    ids, defects = set(), {}
    covered = {(s.file_id, s.position) for s in already_covered if s is not None}
    terms = targets.keys()
    if expand:
        terms.update(expanded_names(targets, fields))
    group_keys = [group.keys() for group in groups] if groups else [terms]
    if groups and expand:
        for group, keys in zip(groups, group_keys):
            keys.update(expanded_names(group, fields))
    # Protocolo só promove se for o próprio ou um protocolo pedido, não o de outro pagamento.
    requested_protocols = {protocol_key(item) for item in groups[-1].protocols} if groups else None
    multiword = {key: field for key, field in terms.items() if " " in key}
    single_word = {key for key in terms if " " not in key}
    # Índice invertido equivalente a ``any(coherent(keys) for keys in group_keys)``: um grupo
    # é coerente se alguma chave achada é fornecedor/CNPJ nele e outra é valor/data nele.
    supplier_groups, detail_groups = defaultdict(set), defaultdict(set)
    for index, keys in enumerate(group_keys):
        for key, field in keys.items():
            if field in ("fornecedor", "cnpj"):
                supplier_groups[key].add(index)
            elif field in ("valor", "data"):
                detail_groups[key].add(index)
    for (
        file_id,
        locator,
        text,
        occurrence,
        candidate,
        protocol,
        tax,
        name,
        cents,
        day,
        center,
    ) in lookup(db, targets, fields=fields, expand=expand):
        normalized = " " + text + " "
        by_field = {}
        tokens = set(text.split(" "))
        found = tokens & single_word
        found.update(key for key in multiword if f" {key} " in normalized)
        for key in found:
            by_field.setdefault(terms[key], set()).add(key)
        matches = set(by_field)
        supplier_hit = bool(matches & {"fornecedor", "cnpj"})

        def coherent(keys):
            fields = {keys[key] for key in found if key in keys}
            return bool(fields & {"fornecedor", "cnpj"}) and bool(fields & {"valor", "data"})

        protocol_hit = "protocolo" in matches
        strongly_related = protocol_hit or bool(
            set().union(*(supplier_groups.get(key, ()) for key in found))
            & set().union(*(detail_groups.get(key, ()) for key in found))
        )
        if not strongly_related:
            continue
        center_token = "x" + re.sub(r"\W", "", center).lower() if center else ""
        observed_centers = {
            token for token in text.split() if re.fullmatch(r"xcc[a-z]{2,12}\d{2}", token)
        }
        unexpected_center = bool(observed_centers - {center_token})
        canonical_amount, sign = amount_keys(cents) if cents is not None else ("", "")
        own_day = "d" + day.replace("-", "") if day else None
        consistent = (
            (cents is None or by_field.get("valor", set()) <= {canonical_amount})
            and (own_day is None or by_field.get("data", set()) <= {own_day})
            and (not tax or by_field.get("cnpj", set()) <= {"c" + tax})
        )
        # Promoção exige protocolo no fragmento ou coerência com as pistas do pedido; um
        # grupo de outro pagamento apenas justifica investigar, nunca cria candidato.
        promoting_protocol = protocol_hit and (
            requested_protocols is None
            or bool(by_field["protocolo"] & (requested_protocols | {protocol_key(protocol or "")}))
        )
        if (
            candidate
            and protocol
            and (promoting_protocol or (coherent(group_keys[-1]) and consistent))
        ):
            ids.add(candidate)
        if (file_id, locator) in covered:
            continue
        observed_signs = (
            token
            for token in ("n" + canonical_amount, "p" + canonical_amount)
            if f" {token} " in normalized
        )
        agrees = (
            occurrence
            and candidate
            and protocol
            and (not supplier_hit or tax in targets.tax_ids or name in targets.suppliers)
            and by_field.get("cnpj", set()) <= {"c" + tax if tax else ""}
            and not unexpected_center
        )
        agrees = (
            agrees
            and by_field.get("protocolo", set()) <= {protocol_key(protocol)}
            and by_field.get("valor", set()) <= {canonical_amount}
            and (not canonical_amount or all(token == sign for token in observed_signs))
            and by_field.get("data", set()) <= {"d" + day.replace("-", "") if day else ""}
        )
        if agrees:
            continue
        if unexpected_center:
            matches.add("cost_center")
        if coherent(group_keys[-1]) and not consistent:
            # O texto confirma o pedido e a extração estruturada o contradiz: não é
            # coincidência dispensável; o registro pode ter sido extraído com erro.
            matches.add("extracao_divergente")
        source = SourceRef(file_id=file_id, position=locator, state=SourceState.QUARANTINED)
        issue_id = "doc-" + str_id(file_id, locator)
        defects[issue_id] = DataIssue(
            issue_id=issue_id,
            kind=IssueKind.UNPARSED_FRAGMENT,
            source=source,
            scope="documental",
            affected_fields=tuple(sorted(matches)),
        )
    return ids, tuple(defects.values())


def str_id(file_id, locator):
    return hashlib.sha256(f"{file_id}\0{locator}".encode()).hexdigest()


def extend(db, request, base, criteria, hydrate):
    started = time.perf_counter_ns()
    ids, reason, defects = set(), None, ()
    status = CoverageStatus.EXECUTED
    try:
        if not criteria:
            status, reason = CoverageStatus.NOT_APPLICABLE, "sem_indicio_validado"
            targets = None
        else:
            targets = make_targets(db, criteria, base.candidates)
            groups = make_groups(db, criteria, base.candidates)
            if not targets.keys():
                status, reason = CoverageStatus.PENDING, "sem_chave_documental"
            else:
                ids, defects = collect(
                    db,
                    targets,
                    groups=groups,
                    already_covered=(
                        item.source
                        for item in base.issues
                        if item.kind in (IssueKind.VERIFIED_DUPLICATE, IssueKind.UNPARSED_FRAGMENT)
                    ),
                )
    except sqlite3.Error, ValueError:
        status, reason, targets = CoverageStatus.FAILED, "erro_na_busca_documental", None
    if status in (CoverageStatus.FAILED, CoverageStatus.PENDING):
        defects = (
            DataIssue(
                issue_id="doc-" + str_id(request.request_id, base.snapshot),
                kind=IssueKind.LOOKUP_FAILURE,
            ),
        )
    candidates = {candidate.candidate_id: candidate for candidate in base.candidates}
    issues = {issue.issue_id: issue for issue in (*base.issues, *defects)}
    if ids:
        extra, related = hydrate(db, ids - candidates.keys(), ())
        candidates.update((candidate.candidate_id, candidate) for candidate in extra)
        issues.update((issue.issue_id, issue) for issue in related)
    covered_ids = tuple(sorted(ids & candidates.keys()))
    coverage = CoverageRecord(
        request_id=request.request_id,
        query="documental",
        query_version=VERSION,
        required=True,
        parameters=(QueryParameter(name="operador", value="OR"),) if targets else (),
        status=status,
        reason=reason,
        candidate_count=len(covered_ids) if status == CoverageStatus.EXECUTED else None,
        candidate_ids=covered_ids,
        issue_ids=tuple(issue.issue_id for issue in defects),
        snapshot=base.snapshot,
        duration_ms=(time.perf_counter_ns() - started) // 1_000_000,
    )
    return RetrievalResult(
        request_id=base.request_id,
        snapshot=base.snapshot,
        candidates=tuple(candidates.values()),
        issues=tuple(issues.values()),
        coverage=(*base.coverage, coverage),
    )
