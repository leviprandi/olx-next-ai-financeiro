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

from . import normalize as norm
from .fragments import verified_xml_protocol, xml_duplicate_comparison
from .linkage import LINK_PAIRS
from .query import COLUMNS, Range, normalize_clue
from .store import (
    FinancialStore,
    decode_occurrence,
    opaque,
    packed,
    snapshot_id,
    source_ref,
)

QUERY_VERSION = "5.0"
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


def protocol_gap_inventory(db):
    for occurrence_id, payload in db.execute(
        """SELECT o.occurrence_id,i.payload FROM occurrences o
           LEFT JOIN issues i USING (occurrence_id)
           WHERE o.protocol IS NULL AND o.relevance!='nao_financeiro'
             AND json_extract(o.facts,'$.protocol.quality')
                 IN ('invalid','parse_failed','unknown_truncated')"""
    ):
        if payload is None:
            raise sqlite3.IntegrityError("lacuna_sem_evidencia")
        yield occurrence_id, DataIssue.model_validate_json(payload)


def relevant_gaps(db, criteria, target_ids=(), *, inventory=protocol_gap_inventory):
    """Cobertura por solicitação e por possível vínculo a ocorrências conhecidas."""
    protocol = next((item for item in criteria if item.column == "protocol"), None)
    others = tuple(item for item in criteria if item is not protocol)
    where, params = clause(others, unknown=True)
    known, known_params = protocol.sql() if protocol else (where, params)
    rows = db.execute(
        f"SELECT occurrence_id,candidate_id FROM occurrences WHERE protocol IS NOT NULL "
        f"AND occurrence_id IN (SELECT occurrence_id FROM issues) AND {known}",
        known_params,
    ).fetchall()
    direct, direct_params = zip(*(item.sql() for item in others)) if others else ((), ())
    # Um valor ausente mantém abertura, mas nenhuma correspondência positiva
    # sustenta concorrência por si só. A consulta de vínculo é independente.
    matching = " OR ".join(direct) or "0"
    rows += db.execute(
        f"""SELECT occurrence_id,candidate_id FROM occurrences
        WHERE protocol IS NULL AND candidate_id IS NOT NULL AND {where} AND ({matching})""",
        (*params, *(value for group in direct_params for value in group)),
    ).fetchall()
    match_targets = packed(sorted(target_ids))
    if target_ids:
        pairs = " UNION ".join(
            f"""SELECT a.occurrence_id,a.candidate_id FROM targets p
            JOIN occurrences a ON a.{first}=p.{first} AND a.{second}=p.{second}
            WHERE a.protocol IS NULL AND a.candidate_id IS NOT NULL"""
            for first, second in LINK_PAIRS
        )
        rows += db.execute(
            f"""WITH targets AS MATERIALIZED (
                SELECT supplier_id,payment_date,amount_cents FROM occurrences
                WHERE protocol IS NOT NULL AND candidate_id IN (SELECT value FROM json_each(?))
            ) {pairs}""",
            (match_targets,),
        ).fetchall()
    # Rastro parcial só acrescenta hipóteses. O protocolo do pedido é comparado
    # também quando não há candidato íntegro para ele no snapshot.
    traces = db.execute(
        """WITH targets AS MATERIALIZED (
            SELECT protocol,supplier_id,payment_date,amount_cents FROM occurrences
            WHERE protocol IS NOT NULL AND candidate_id IN (SELECT value FROM json_each(?))
        ), protocols AS (
            SELECT protocol FROM targets UNION SELECT value FROM json_each(?)
        )
        SELECT a.occurrence_id,p.protocol,a.file_id,a.position,a.state
        FROM fragment_hints h JOIN occurrences a USING (occurrence_id)
        JOIN protocols p ON p.protocol LIKE h.value || '%' WHERE h.kind='protocol'
        UNION
        SELECT a.occurrence_id,p.protocol,a.file_id,a.position,a.state
        FROM fragment_hints h JOIN occurrences a USING (occurrence_id)
        JOIN targets p ON p.supplier_id=h.value
            AND (p.payment_date=a.payment_date OR p.amount_cents=a.amount_cents)
        WHERE h.kind='tax_id'""",
        (match_targets, packed(protocol.values if protocol else ())),
    ).fetchall()
    # A lacuna sem fronteira permanece impeditiva. Um registro XML v2
    # autônomo, com protocolo comprovadamente vazio e data/valor validados no
    # elemento de abertura, tem alcance avaliável pelas duas regras da PI-04.
    segments = db.execute(
        """SELECT occurrence_id,file_id,position,state FROM occurrences
           WHERE (parsing IN ('gap','truncated') AND relevance!='nao_financeiro'
                  AND (bounded=0 OR protocol IS NULL))
              OR (protocol IS NULL AND layout IN ('xml_v1','xml_v2')
                  AND json_extract(facts,'$.protocol.original')='estrutura XML não mapeada')"""
    ).fetchall()
    # O inventário de campos degradados independe de fragment_hints. A única
    # identidade de um campo não extraído aceita aqui vem de folhas completas
    # verificadas pelo parser, registrada no defeito durante a ingestão.
    scoped, possible_competitors = [], {}
    target_protocols = {
        row[0]
        for row in db.execute(
            "SELECT protocol FROM payments WHERE candidate_id IN (SELECT value FROM json_each(?))",
            (match_targets,),
        )
        if row[0]
    } | set(protocol.values if protocol else ())
    for occurrence_id, issue in inventory(db):
        scope = issue.scope
        if scope and scope.startswith("protocolo:"):
            # A consulta por evidência financeira também pode encontrar um
            # concorrente cuja identidade teve recuperação estrutural.
            if scope.removeprefix("protocolo:") in target_protocols:
                scoped.append(issue)
            else:
                possible_competitors[occurrence_id] = issue
        else:
            scoped.append(issue)
    if possible_competitors and not protocol:
        scoped.extend(
            possible_competitors[ident]
            for (ident,) in db.execute(
                f"SELECT occurrence_id FROM occurrences "
                f"WHERE occurrence_id IN (SELECT value FROM json_each(?)) AND {where}",
                (packed(sorted(possible_competitors)), *params),
            )
        )
    compatible_ids = {ident for ident, _ in rows}
    material_ids = compatible_ids | {entry[0] for entry in traces}
    residual, unresolved_originals = original_protocol_scope(db, match_targets, material_ids)
    issue_rows = db.execute(
        "SELECT i.payload FROM issues i JOIN sources s ON s.file_id=i.file_id "
        "WHERE i.occurrence_id IS NULL AND s.kind!='catalog'"
    )
    issues = [DataIssue.model_validate_json(row[0]) for row in issue_rows]
    # A lacuna de rastro fica solta mesmo se outros campos refutarem a
    # correspondência literal. Seu escopo indica hipótese, jamais identidade.
    trace_issues = tuple(
        DataIssue(
            issue_id=opaque("is", ident, "rastro_identidade", protocol),
            kind=IssueKind.UNPARSED_FRAGMENT,
            source=source_ref(file_id, position, SourceState(state)),
            scope=f"vinculo:{protocol}",
            affected_fields=("protocol",),
        )
        for ident, protocol, file_id, position, state in traces
    )
    issues.extend((*trace_issues, *scoped))
    for issue in (*scoped, *trace_issues):
        if proof := verify_xml_duplicate(db, issue):
            issues.append(proof)
    occurrence_ids = {ident for ident, _ in rows if ident}
    auxiliary = {candidate for _, candidate in rows if candidate}
    issues.extend(residual)
    residual_sources = {item.source for item in residual}
    segment_ids = {
        ident
        for ident, file_id, position, state in segments
        if source_ref(file_id, position, SourceState(state)) not in residual_sources
    }
    return occurrence_ids | segment_ids | unresolved_originals, auxiliary, issues


def original_protocol_scope(db, targets, material_ids):
    """Delimitação observável, restrita à ausência original em origem demonstrada."""
    snapshot = snapshot_id(db)
    admitted, unresolved = [], set()
    for ident, file_id, position, state, parsing, empty, compared in db.execute(
        """WITH targets AS MATERIALIZED (
               SELECT candidate_id,
                   CASE WHEN count(DISTINCT supplier_id)=1 THEN min(supplier_id) END AS supplier_id,
                   CASE WHEN count(DISTINCT payment_date)=1 THEN min(payment_date) END AS payment_date,
                   CASE WHEN count(DISTINCT amount_cents)=1 THEN min(amount_cents) END AS amount_cents,
                   CASE WHEN count(DISTINCT cost_center)=1 THEN min(cost_center) END AS cost_center
               FROM occurrences WHERE protocol IS NOT NULL
                 AND candidate_id IN (SELECT value FROM json_each(?))
               GROUP BY candidate_id
           ), originals AS MATERIALIZED (
               SELECT a.*,
                   a.layout='xml_v2' AND a.parsing IN ('intact','recovered')
                   AND NOT EXISTS (SELECT 1 FROM json_each(a.raw) WHERE type!='null') AS empty
               FROM occurrences a
               WHERE a.protocol IS NULL AND a.candidate_id IS NOT NULL AND a.bounded=1
                 AND json_extract(a.facts,'$.protocol.quality')
                     IN ('original_absent','original_empty')
           )
           SELECT a.occurrence_id,a.file_id,a.position,a.state,a.parsing,a.empty,
               EXISTS (SELECT 1 FROM targets) AND NOT EXISTS (
                   SELECT 1 FROM targets p WHERE
                       (a.supplier_id=p.supplier_id AND a.cost_center IS NOT NULL
                        AND a.cost_center IS NOT p.cost_center)
                       OR COALESCE(
                           (a.payment_date!=p.payment_date AND a.amount_cents!=p.amount_cents)
                           OR (a.parsing IN ('intact','recovered')
                               AND a.supplier_id!=p.supplier_id
                               AND (a.payment_date!=p.payment_date
                                    OR a.amount_cents!=p.amount_cents)), 0
                       )=0
               )
               AND NOT EXISTS (
                   SELECT 1 FROM json_each(a.raw) x
                   WHERE x.key GLOB 'coluna:*' OR x.key GLOB 'campo:*'
                      OR x.key GLOB 'xml_atributo:*' OR x.key GLOB 'xml_filho:*'
                      OR x.key GLOB 'xml_texto:*'
               )
           FROM originals a""",
        (targets,),
    ):
        if ident in material_ids or not (empty or compared):
            unresolved.add(ident)
            continue
        fields = (
            ()
            if empty
            else ("payment_date", "amount_cents")
            if parsing == "gap"
            else ("supplier_id", "payment_date", "amount_cents")
        )
        scope = (
            "registro_vazio_em_layout_documentado"
            if empty
            else "lacunas_delimitadas_com_data_e_valor_incompativeis"
            if parsing == "gap"
            else "ausencia_original_com_confronto_contextual"
        )
        admitted.append(
            DataIssue(
                issue_id=opaque("is", snapshot, ident, scope),
                kind=IssueKind.HISTORICAL_UNCERTAINTY,
                source=source_ref(file_id, position, SourceState(state)),
                scope=scope,
                affected_fields=fields,
            )
        )
    return admitted, unresolved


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
    checks, parameters = [], []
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
    return {
        row[0]
        for row in db.execute(
            "SELECT p.candidate_id FROM payments p WHERE p.protocol IS NOT NULL AND "
            + " AND ".join(checks),
            parameters,
        )
    }


class SQLiteRetrieval:
    def __init__(self, store: FinancialStore):
        self.store = store
        self._protocol_gap_cache: tuple[str, tuple[tuple[str, DataIssue], ...]] | None = None

    def open_protocols(self, db):
        snapshot = snapshot_id(db)
        cache = self._protocol_gap_cache
        if cache is None or cache[0] != snapshot:
            cache = (snapshot, tuple(protocol_gap_inventory(db)))
            self._protocol_gap_cache = cache
        return cache[1]

    def retrieve(self, request: Request, interpretation: InterpretedRequest) -> RetrievalResult:
        interpretation.verify_evidence(request.text)
        with self.store.read() as db:
            return self.retrieve_in_snapshot(
                db, request, interpretation, inventory=self.open_protocols
            )

    @staticmethod
    def retrieve_in_snapshot(
        db,
        request: Request,
        interpretation: InterpretedRequest,
        *,
        inventory=protocol_gap_inventory,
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
                    occurrence_gaps, ids, source_issues = function(
                        db, criteria, selected, inventory=inventory
                    )
                    gaps.update(occurrence_gaps)
                else:
                    ids, source_issues = function(db, criteria), []
                    occurrence_gaps = set()
                _, related = hydrate(db, ids, occurrence_gaps)
                residual = tuple(
                    item for item in source_issues if item.kind == IssueKind.HISTORICAL_UNCERTAINTY
                )
                items = {
                    item.issue_id: item
                    for item in (*related, *source_issues)
                    if item.kind != IssueKind.HISTORICAL_UNCERTAINTY
                }
                if residual:
                    record(
                        "risco_historico",
                        criteria=criteria,
                        defects=residual,
                        started=started,
                        required=False,
                    )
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
            return RetrievalResult(
                request_id=request.request_id,
                snapshot=snapshot,
                candidates=(),
                issues=(),
                coverage=tuple(coverage),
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
        operation("lacunas", relevant_gaps, relevant, gap_query=True)
        candidates, related = hydrate(db, selected, gaps)
        issues.update((item.issue_id, item) for item in related)
        return RetrievalResult(
            request_id=request.request_id,
            snapshot=snapshot,
            candidates=candidates,
            issues=tuple(issues.values()),
            coverage=tuple(coverage),
        )
