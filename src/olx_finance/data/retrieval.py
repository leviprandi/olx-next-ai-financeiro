"""Plano obrigatório independente da investigação; resultados internos sem top-K."""

import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from rapidfuzz import fuzz, process

from olx_finance.contracts.interpretation import (
    Clue,
    Intent,
    InterpretedRequest,
    MentionStatus,
    Precision,
)
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import (
    CoverageRecord,
    CoverageStatus,
    DataIssue,
    IssueKind,
    PaymentCandidate,
    QueryParameter,
    RetrievalResult,
    SourceState,
)

from . import documentary
from . import normalize as norm
from .fragments import verified_xml_protocol, xml_duplicate_comparison
from .linkage import LINK_FIELDS, LINK_PAIRS
from .query import COLUMNS, Range, normalize_clue
from .store import (
    FinancialStore,
    decode_occurrence,
    opaque,
    packed,
    snapshot_id,
    source_ref,
)

QUERY_VERSION = "contextual-1.0"
OCCURRENCE_COLUMNS = "occurrence_id,file_id,position,state,facts"
DUPLICATE_FIELDS = ("supplier_id", "payment_date", "amount_cents", "cost_center")
# Parâmetro experimental de geração de hipóteses, com validação privada pendente.
FUZZY_CUTOFF = 80


@dataclass(frozen=True)
class Criterion:
    column: str
    values: tuple[str | Range, ...]
    equivalent_ids: tuple[str, ...] = ()

    def sql(self, *, unknown=False, alias=""):
        column = alias + self.column
        options, params = [], []
        literals = tuple(value for value in self.values if isinstance(value, str))
        if literals:
            options.append(f"{column} IN (SELECT value FROM json_each(?))")
            params.append(packed(literals))
        for value in self.values:
            if isinstance(value, Range):
                if self.column == "amount_cents" and not value.signed:
                    low, high = sorted((abs(value.lower), abs(value.upper)))
                    if value.lower <= 0 <= value.upper:
                        low = 0
                    options.append(f"({column} BETWEEN ? AND ? OR {column} BETWEEN ? AND ?)")
                    params.extend((low, high, -high, -low))
                    continue
                options.append(f"{column} BETWEEN ? AND ?")
                params.extend(
                    part.isoformat() if isinstance(part, date) else part
                    for part in (value.lower, value.upper)
                )
        if self.equivalent_ids:
            options.append(f"{alias}supplier_id IN (SELECT value FROM json_each(?))")
            params.append(packed(self.equivalent_ids))
        if unknown:
            if self.column == "supplier_name":
                # Nome sem equivalência é evidência aberta: grafia/alias desconhecidos
                # não demonstram que um defeito pertence a outro fornecedor.
                options.append("1")
            else:
                options.append(f"{column} IS NULL")
        return "(" + " OR ".join(options or ["0"]) + ")", params


def clause(criteria, *, unknown=False, alias=""):
    pieces, parameters = [], []
    for criterion in criteria:
        sql, values = criterion.sql(unknown=unknown, alias=alias)
        pieces.append(sql)
        parameters.extend(values)
    return " AND ".join(pieces) or "1", parameters


def resolve_names(db, mention: str, *, fuzzy=False):
    try:
        tax = norm.tax_id(mention)
    except ValueError:
        tax = None
    if tax:
        exists = db.execute(
            "SELECT 1 FROM supplier_aliases WHERE supplier_id=? UNION ALL "
            "SELECT 1 FROM occurrences WHERE supplier_id=? LIMIT 1",
            (tax, tax),
        ).fetchone()
        return (), (tax,) if exists else ()
    literal = norm.name(mention)
    if not literal:
        return (), ()
    exact = bool(
        db.execute(
            "SELECT 1 FROM supplier_aliases WHERE alias=? UNION ALL "
            "SELECT 1 FROM occurrences WHERE supplier_name=? LIMIT 1",
            (literal, literal),
        ).fetchone()
    )
    if exact and not fuzzy:
        names = (literal,)
    elif fuzzy:
        vocabulary = [
            row[0]
            for row in db.execute(
                "SELECT alias FROM supplier_aliases UNION SELECT DISTINCT supplier_name "
                "FROM occurrences WHERE supplier_name IS NOT NULL ORDER BY 1"
            )
        ]
        names = (
            tuple(
                candidate
                for candidate, _, _ in process.extract(
                    literal, vocabulary, scorer=fuzz.ratio, score_cutoff=FUZZY_CUTOFF, limit=None
                )
                if candidate != literal
            )
            if len(literal) >= 4
            else ()
        )
    else:
        names = ()
    suppliers = (
        ()
        if not names
        else tuple(
            row[0]
            for row in db.execute(
                "SELECT DISTINCT supplier_id FROM supplier_aliases WHERE alias IN "
                "(SELECT value FROM json_each(?)) ORDER BY supplier_id",
                (packed(names),),
            )
        )
    )
    return names, suppliers


def query_parameters(criteria):
    parameters = []
    for selected in criteria:
        for value in selected.values:
            if isinstance(value, Range):
                parameters.extend(
                    (
                        QueryParameter(name=f"{selected.column}_de", value=value.lower),
                        QueryParameter(name=f"{selected.column}_ate", value=value.upper),
                    )
                )
            else:
                parameters.append(QueryParameter(name=selected.column, value=value))
        parameters.extend(
            QueryParameter(name="supplier_id_equivalente", value=value)
            for value in selected.equivalent_ids
        )
    return tuple(parameters)


def candidate_ids(db, criteria):
    # O protocolo explícito tem busca própria: outros indícios contraditórios
    # permanecem disponíveis ao verificador. Consultas compostas também são registradas.
    where, params = clause(criteria)
    return {
        row[0]
        for row in db.execute(
            f"SELECT DISTINCT candidate_id FROM occurrences WHERE candidate_id IS NOT NULL AND {where}",
            params,
        )
    }


def observable_defects(db, criteria, target_ids):
    """Recupera defeitos pertinentes ao pedido ou a uma ocorrência encontrada."""
    protocols = tuple(
        value for item in criteria if item.column == "protocol" for value in item.values
    )
    financial = tuple(item for item in criteria if item.column not in ("protocol", "cost_center"))
    checks, positive, params, positives = [], [], [], []
    for item in financial:
        match, values = item.sql(alias="a.")
        unknown = (
            "(a.supplier_id IS NULL AND a.supplier_name IS NULL)"
            if item.column == "supplier_name"
            else f"a.{item.column} IS NULL"
        )
        checks.append(f"({match} OR {unknown})")
        positive.append(match)
        params.extend(values)
        positives.extend(values)
    direct = f"({' AND '.join(checks)}) AND ({' OR '.join(positive)})" if checks else "0"
    # Duas concordâncias podem sinalizar via discordante. Uma concordância
    # ainda justifica examinar um registro incompleto se nenhum fato o contradiz.
    requested_dates = next((item.values for item in financial if item.column == "payment_date"), ())
    date_hint, date_params = Criterion("value", requested_dates).sql(alias="d.")
    equality = [f"a.{f}=p.{f}" for f in LINK_FIELDS]
    pair = " OR ".join(f"(a.{x}=p.{x} AND a.{y}=p.{y})" for x, y in LINK_PAIRS)
    compatible = " AND ".join(f"COALESCE({compare}, 1)" for compare in equality)
    # Com CNPJ ausente, uma grafia registrada pode ainda corresponder a um
    # nome da mesma fornecedora. Uma concordância financeira isolada, com
    # nome diferente verificável, não basta para supor outra via.
    supplier_compatible = """
        a.supplier_id IS NOT NULL OR a.supplier_name IS NULL
        OR a.supplier_name=p.supplier_name
        OR EXISTS (SELECT 1 FROM supplier_aliases n
            WHERE n.alias=a.supplier_name AND n.supplier_id=p.supplier_id)
        OR (p.supplier_id IS NULL AND p.supplier_name IS NULL)
    """
    linked = (
        f"({pair}) OR (({' OR '.join(equality)}) AND ({compatible}) AND ({supplier_compatible}))"
    )
    rows = db.execute(
        f"""WITH targets AS MATERIALIZED (
            SELECT protocol,supplier_id,supplier_name,payment_date,amount_cents FROM occurrences
            WHERE protocol IS NOT NULL AND candidate_id IN (SELECT value FROM json_each(?))
        ), requested AS (
            SELECT protocol FROM targets UNION SELECT value FROM json_each(?)
        ), traced AS (
            SELECT a.occurrence_id,p.protocol
            FROM fragment_hints h JOIN occurrences a USING (occurrence_id)
            JOIN requested p ON p.protocol LIKE h.value || '%'
            WHERE h.kind IN ('protocol','fragment_protocol') AND a.protocol IS NULL
            UNION
            SELECT a.occurrence_id,p.protocol
            FROM fragment_hints h JOIN occurrences a USING (occurrence_id)
            JOIN targets p ON p.supplier_id=h.value
                AND (p.payment_date=a.payment_date OR p.amount_cents=a.amount_cents)
            WHERE h.kind='tax_id' AND a.protocol IS NULL
            UNION
            SELECT a.occurrence_id,p.protocol
            FROM fragment_hints h JOIN occurrences a USING (occurrence_id)
            JOIN targets p ON p.payment_date=h.value
            WHERE h.kind='fragment_date' AND a.protocol IS NULL
        )
        SELECT a.occurrence_id,a.candidate_id,a.file_id,a.position,a.state,t.protocol
        FROM occurrences a LEFT JOIN traced t USING (occurrence_id)
        WHERE a.protocol IS NULL AND a.relevance!='nao_financeiro' AND (
            t.protocol IS NOT NULL OR ({direct}) OR
            EXISTS (SELECT 1 FROM fragment_hints d WHERE d.occurrence_id=a.occurrence_id
                AND d.kind='fragment_date' AND {date_hint}) OR
            (a.position='arquivo' AND a.parsing IN ('gap','truncated')
                AND a.reason NOT IN ('sem_registros','aba_vazia','arquivo_vazio')) OR
            EXISTS (SELECT 1 FROM targets p WHERE {linked}) OR
            EXISTS (SELECT 1 FROM issues i JOIN requested p
                ON json_extract(i.payload,'$.scope')='protocolo:'||p.protocol
                WHERE i.occurrence_id=a.occurrence_id)
        )""",
        (packed(sorted(target_ids)), packed(protocols), *params, *positives, *date_params),
    ).fetchall()
    occurrences = {row[0] for row in rows}
    auxiliary = {row[1] for row in rows if row[1] is not None}
    issues = [
        DataIssue.model_validate_json(payload)
        for (payload,) in db.execute(
            """SELECT i.payload FROM issues i JOIN sources s ON s.file_id=i.file_id
            WHERE i.occurrence_id IS NULL AND s.kind!='catalog'
            UNION ALL
            SELECT i.payload FROM issues i JOIN occurrences a USING (occurrence_id)
            WHERE a.occurrence_id IN (SELECT value FROM json_each(?))
              AND json_extract(i.payload,'$.scope') IS NOT NULL""",
            (packed(sorted(occurrences)),),
        )
    ]
    scoped = {(issue.source, issue.scope) for issue in issues}
    for ident, _, file_id, position, state, protocol in rows:
        source = source_ref(file_id, position, SourceState(state))
        if protocol is not None and (source, f"protocolo:{protocol}") not in scoped:
            issues.append(
                DataIssue(
                    issue_id=opaque("is", ident, "rastro_identidade", protocol),
                    kind=IssueKind.UNPARSED_FRAGMENT,
                    source=source,
                    scope=f"vinculo:{protocol}",
                    affected_fields=("protocol",),
                )
            )
    # Prova obrigatória detecta divergência. Equivalência exige o confronto
    # integral da origem pela operação de investigação.
    for issue in tuple(issues):
        if proof := verify_xml_duplicate(db, issue):
            issues.append(proof)
    return occurrences, auxiliary, tuple({issue.issue_id: issue for issue in issues}.values())


def verify_xml_duplicate(db, issue, *, investigate=False):
    """Confronta protocolos integrais das folhas de origem, sem validar por rastro."""
    if issue.source is None:
        return None
    prefix, _, protocol = (issue.scope or "").partition(":")
    if prefix not in {"vinculo", "protocolo"}:
        return None
    fields = ",".join(DUPLICATE_FIELDS)
    row = db.execute(
        f"""SELECT json_extract(facts,'$.protocol.original'),{fields},
                   copy_number,json_extract(raw,'$.xml_origem')
            FROM occurrences WHERE file_id=? AND position=? AND layout='xml_v1'
              AND parsing IN ('intact','recovered')
              AND json_extract(facts,'$.protocol.quality')='parse_failed'""",
        (issue.source.file_id, issue.source.position),
    ).fetchone()
    if row is None:
        return None
    if verified_xml_protocol(row[0]) != protocol:
        return None
    peers = db.execute(
        f"""SELECT {fields},copy_number,json_extract(raw,'$.xml_origem'),state
            FROM occurrences WHERE protocol=?""",
        (protocol,),
    ).fetchall()
    conflicts = {
        field
        for peer in peers
        for field, fact, other in zip(DUPLICATE_FIELDS, row[1:], peer)
        if fact is not None and other is not None and fact != other
    }
    if conflicts:
        return DataIssue(
            issue_id=opaque(
                "is", issue.source.file_id, issue.source.position, protocol, "conflito"
            ),
            kind=IssueKind.MATERIAL_CONFLICT,
            source=issue.source,
            scope=f"protocolo:{protocol}",
            affected_fields=tuple(sorted(conflicts)),
        )
    if not investigate or None in row[1:6]:
        return None
    # A árvore inteira precisa corresponder à via íntegra após verificar o
    # protocolo repetido e a representação monetária definida pelo XML v1.
    comparison = xml_duplicate_comparison(row[6], protocol)
    if comparison is None or not any(
        peer[:5] == row[1:6]
        and peer[6] in (SourceState.INTACT, SourceState.RECOVERED_VALIDATED)
        and xml_duplicate_comparison(peer[5], protocol) == comparison
        for peer in peers
    ):
        return None
    return DataIssue(
        issue_id=opaque("is", issue.source.file_id, issue.source.position, protocol, "duplicata"),
        kind=IssueKind.VERIFIED_DUPLICATE,
        source=issue.source,
        scope=f"protocolo:{protocol}",
        affected_fields=("protocol",),
    )


def hydrate(db, candidates, gap_ids):
    issues = {}
    occurrences = defaultdict(list)
    candidate_issues = defaultdict(list)
    if candidates:
        placeholders = "SELECT value FROM json_each(?)"
        for *row, candidate in db.execute(
            f"SELECT {OCCURRENCE_COLUMNS},candidate_id FROM occurrences "
            f"WHERE candidate_id IN ({placeholders}) ORDER BY candidate_id,file_id,position",
            (packed(sorted(candidates)),),
        ):
            occurrences[candidate].append(decode_occurrence(row))
        for payload, candidate in db.execute(
            f"SELECT payload,candidate_id FROM issues WHERE candidate_id IN ({placeholders}) "
            "ORDER BY issue_id",
            (packed(sorted(candidates)),),
        ):
            issue = DataIssue.model_validate_json(payload)
            protocol = occurrences[candidate][0].protocol.value
            if issue.scope == candidate and protocol:
                issue = issue.model_copy(update={"scope": f"protocolo:{protocol}"})
            issues[issue.issue_id] = issue
            candidate_issues[candidate].append(issue.issue_id)
    if gap_ids:
        for (payload,) in db.execute(
            "SELECT payload FROM issues WHERE occurrence_id IN (SELECT value FROM json_each(?)) ORDER BY issue_id",
            (packed(sorted(gap_ids)),),
        ):
            issue = DataIssue.model_validate_json(payload)
            issues.setdefault(issue.issue_id, issue)
    results = tuple(
        PaymentCandidate(
            candidate_id=candidate,
            protocol=rows[0].protocol.value,
            occurrences=tuple(rows),
            issue_ids=tuple(candidate_issues[candidate]),
        )
        for candidate, rows in sorted(occurrences.items())
    )
    return results, tuple(issues.values())


def partial_candidates(db, criteria):
    """Campos desconhecidos de registros com protocolo podem ocultar concorrentes.

    Um pagamento lógico entra se houver ao menos uma ocorrência compatível ou
    se as vias, em conjunto, não permitirem refutar algum dos indícios.
    """
    if not criteria:
        return set()
    exact_protocol = next((item for item in criteria if item.column == "protocol"), None)
    if exact_protocol:
        return candidate_ids(db, (exact_protocol,))
    # Comparar por campo entre as ocorrências do mesmo protocolo, sem construir
    # uma ocorrência sintética. Um indício conhecido contradiz a hipótese apenas
    # quando não há valor compatível nem desconhecido para esse indício.
    checks, positives, parameters, positive_params = [], [], [], []
    for selected in criteria:
        if selected.column == "supplier_name":
            check, values = selected.sql(alias="o.")
            check = f"({check} OR o.supplier_name IS NULL OR o.supplier_id IS NULL)"
        else:
            check, values = selected.sql(unknown=True, alias="o.")
        checks.append(
            f"EXISTS (SELECT 1 FROM occurrences o WHERE o.candidate_id=p.candidate_id AND {check})"
        )
        parameters.extend(values)
        positive, args = selected.sql(alias="o.")
        positives.append(positive)
        positive_params.extend(args)
    return {
        row[0]
        for row in db.execute(
            "SELECT p.candidate_id FROM payments p WHERE p.protocol IS NOT NULL AND "
            + " AND ".join(checks)
            + " AND EXISTS (SELECT 1 FROM occurrences o WHERE o.candidate_id=p.candidate_id AND ("
            + " OR ".join(positives)
            + "))",
            (*parameters, *positive_params),
        )
    }


class SQLiteRetrieval:
    def __init__(self, store: FinancialStore, *, document_search: bool = False):
        self.store = store
        self.document_search = document_search

    def retrieve(self, request: Request, interpretation: InterpretedRequest) -> RetrievalResult:
        interpretation.verify_evidence(request.text)
        with self.store.read() as db:
            return self.retrieve_in_snapshot(
                db, request, interpretation, document_search=self.document_search
            )

    @staticmethod
    def retrieve_in_snapshot(
        db, request: Request, interpretation: InterpretedRequest, *, document_search=False
    ):
        interpretation.verify_evidence(request.text)
        snapshot = snapshot_id(db)
        coverage = []
        selected = set()
        gaps = set()
        issues = {}

        def record(
            query,
            *,
            status=CoverageStatus.EXECUTED,
            criteria=(),
            ids=(),
            defects=(),
            reason=None,
            started=None,
            required=True,
        ):
            if status == CoverageStatus.PENDING and not defects:
                defects = (
                    DataIssue(
                        issue_id=opaque("is", request.request_id, snapshot, query),
                        kind=IssueKind.LOOKUP_FAILURE,
                    ),
                )
            issues.update((item.issue_id, item) for item in defects)
            executed = status == CoverageStatus.EXECUTED
            coverage.append(
                CoverageRecord(
                    request_id=request.request_id,
                    snapshot=snapshot,
                    query=query,
                    query_version=QUERY_VERSION,
                    required=required,
                    parameters=query_parameters(criteria),
                    status=status,
                    reason=reason,
                    candidate_count=len(ids) if executed else None,
                    candidate_ids=tuple(sorted(ids)),
                    issue_ids=tuple(sorted(item.issue_id for item in defects)),
                    duration_ms=(time.perf_counter_ns() - started) // 1_000_000
                    if started
                    else None,
                )
            )

        def operation(query, function, criteria=(), *, gap_query=False):
            started = time.perf_counter_ns()
            try:
                if gap_query:
                    occurrence_gaps, ids, source_issues = function(db, criteria, selected)
                    gaps.update(occurrence_gaps)
                else:
                    ids, source_issues = function(db, criteria), []
                    occurrence_gaps = set()
                _, related = hydrate(db, selected | ids if gap_query else ids, occurrence_gaps)
                items = {item.issue_id: item for item in (*related, *source_issues)}
                selected.update(ids)
                record(
                    query,
                    criteria=criteria,
                    ids=ids,
                    defects=tuple(items.values()),
                    started=started,
                )
            except sqlite3.Error:
                issue = DataIssue(
                    issue_id=opaque("is", request.request_id, snapshot, query),
                    kind=IssueKind.LOOKUP_FAILURE,
                )
                record(
                    query,
                    criteria=criteria,
                    status=CoverageStatus.FAILED,
                    reason="erro_sqlite",
                    defects=(issue,),
                    started=started,
                )

        active = tuple(
            mention
            for mention in interpretation.mentions
            if mention.status in (MentionStatus.AFFIRMED, MentionStatus.ALTERNATIVE)
            and mention.precision != Precision.INFERRED
        )
        if interpretation.intent == Intent.OTHER or not active:
            reason = (
                "intencao_fora_do_escopo"
                if interpretation.intent == Intent.OTHER
                else "sem_indicio"
            )
            for query in ("estruturada", "aproximada", "concorrentes", "lacunas"):
                record(query, status=CoverageStatus.NOT_APPLICABLE, reason=reason)
            result = RetrievalResult(
                request_id=request.request_id,
                snapshot=snapshot,
                candidates=(),
                issues=(),
                coverage=tuple(coverage),
            )
            return (
                documentary.extend(db, request, result, (), hydrate) if document_search else result
            )

        values = defaultdict(list)
        for index, mention in enumerate(active, 1):
            try:
                normalized = normalize_clue(
                    mention.field,
                    mention.literal,
                    mention.precision,
                    request.requester.local_reference_at.date(),
                )
                values[mention.field].append(normalized)
            except OverflowError, ValueError:
                record(
                    f"normalizar_{mention.field}_{index}",
                    status=CoverageStatus.PENDING,
                    reason="indicio_sem_normalizacao_verificavel",
                    criteria=(Criterion(COLUMNS[mention.field], (mention.literal,)),),
                )

        base = tuple(
            Criterion(COLUMNS[field], tuple(dict.fromkeys(items)))
            for field, items in values.items()
            if field != Clue.SUPPLIER
        )
        protocols = tuple(c for c in base if c.column == "protocol")
        if protocols:
            operation("protocolo_exato", candidate_ids, protocols)
        supplier_terms = values.get(Clue.SUPPLIER, ())
        exact_names, exact_ids, fuzzy_names, fuzzy_ids = set(), set(), set(), set()
        if supplier_terms:
            start = time.perf_counter_ns()
            try:
                unresolved = set()
                for term in supplier_terms:
                    names, ids = resolve_names(db, term)
                    exact_names.update(names)
                    exact_ids.update(ids)
                    approximation_requested = any(
                        m.field == Clue.SUPPLIER
                        and norm.name(m.literal) == term
                        and m.precision in (Precision.APPROXIMATE, Precision.PARTIAL)
                        for m in active
                    )
                    if not names or approximation_requested:
                        other_names, other_ids = resolve_names(db, term, fuzzy=True)
                        fuzzy_names.update(other_names)
                        fuzzy_ids.update(other_ids)
                        if not names and not other_names:
                            unresolved.add(term)
                record(
                    "fornecedor",
                    criteria=(
                        Criterion(
                            "supplier_name",
                            tuple(supplier_terms),
                            tuple(sorted(exact_ids | fuzzy_ids)),
                        ),
                    ),
                    started=start,
                )
                if unresolved:
                    record(
                        "vincular_fornecedor",
                        status=CoverageStatus.PENDING,
                        reason="nome_sem_hipotese_cadastral_ou_financeira",
                        criteria=(Criterion("supplier_name", tuple(sorted(unresolved))),),
                    )
                    if base:
                        operation(
                            "outros_indicios_sem_vincular_fornecedor", partial_candidates, base
                        )
            except sqlite3.Error:
                issue = DataIssue(
                    issue_id=opaque("is", request.request_id, snapshot, "fornecedor"),
                    kind=IssueKind.LOOKUP_FAILURE,
                )
                record(
                    "fornecedor",
                    status=CoverageStatus.FAILED,
                    reason="erro_sqlite",
                    defects=(issue,),
                    started=start,
                )

        exact = base
        approximate = base
        relevant = base
        if supplier_terms:
            exact += (
                Criterion(
                    "supplier_name",
                    tuple(sorted(set(supplier_terms) | exact_names)),
                    tuple(sorted(exact_ids)),
                ),
            )
            approximate += (
                Criterion("supplier_name", tuple(sorted(fuzzy_names)), tuple(sorted(fuzzy_ids))),
            )
            relevant += (
                Criterion(
                    "supplier_name",
                    tuple(sorted(set(supplier_terms) | exact_names | fuzzy_names)),
                    tuple(sorted(exact_ids | fuzzy_ids)),
                ),
            )
        if supplier_terms and Clue.TAX_ID in values:
            operation("cnpj_com_demais_indicios", candidate_ids, base)
        if exact:
            operation("estruturada", candidate_ids, exact)
            operation("concorrentes", partial_candidates, relevant)
            financial = tuple(c for c in relevant if c.column != "cost_center")
            if financial and financial != relevant and not protocols:
                operation("concorrentes_sem_centro", partial_candidates, financial)
        else:
            for query in ("estruturada", "concorrentes"):
                record(query, status=CoverageStatus.PENDING, reason="sem_indicio_normalizado")
        if fuzzy_names or fuzzy_ids:
            operation("aproximada", candidate_ids, approximate)
        else:
            record(
                "aproximada",
                status=CoverageStatus.NOT_APPLICABLE,
                reason="sem_hipotese_aproximada_distinta",
            )
        operation("lacunas", observable_defects, relevant, gap_query=True)
        candidates, related = hydrate(db, selected, gaps)
        issues.update((item.issue_id, item) for item in related)
        if document_search:
            started = time.perf_counter_ns()
            try:
                proofs = tuple(
                    proof
                    for item in tuple(issues.values())
                    if (proof := verify_xml_duplicate(db, item, investigate=True))
                    and proof.kind == IssueKind.VERIFIED_DUPLICATE
                )
                record("equivalencia_xml", defects=proofs, started=started)
            except sqlite3.Error:
                record(
                    "equivalencia_xml",
                    status=CoverageStatus.FAILED,
                    reason="erro_sqlite",
                    defects=(
                        DataIssue(
                            issue_id=opaque("is", request.request_id, snapshot, "equivalencia_xml"),
                            kind=IssueKind.LOOKUP_FAILURE,
                        ),
                    ),
                    started=started,
                )
        result = RetrievalResult(
            request_id=request.request_id,
            snapshot=snapshot,
            candidates=candidates,
            issues=tuple(issues.values()),
            coverage=tuple(coverage),
        )
        return (
            documentary.extend(db, request, result, relevant, hydrate)
            if document_search
            else result
        )
