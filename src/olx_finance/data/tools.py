"""Ferramentas internas vinculadas a um pedido e a um snapshot do backend."""

import secrets
import time

from olx_finance.contracts.interpretation import Clue, Intent, MentionStatus, Precision
from olx_finance.contracts.request import IdentityStatus
from olx_finance.contracts.retrieval import (
    CoverageRecord,
    CoverageStatus,
    IssueKind,
    PaymentCandidate,
)
from olx_finance.contracts.tools import (
    DocumentSearchArgs,
    InternalToolResult,
    SupplierHypothesis,
    ToolContext,
)

from . import documentary
from . import normalize as norm
from .query import normalize_clue
from .retrieval import (
    QUERY_VERSION,
    Criterion,
    candidate_ids,
    hydrate,
    observable_defects,
    partial_candidates,
    query_parameters,
    resolve_names,
    verify_xml_duplicate,
)
from .store import snapshot_id


class BoundFinancialTools:
    """O integrador emite referências somente a partir de evidências internas.

    O retorno implementa FinancialTools e precisa passar pela projeção autorizada
    do Pacote 0 antes de ingressar no contexto do modelo.
    """

    def __init__(self, retrieval, request, interpretation, result):
        interpretation.verify_evidence(request.text)
        if (
            result.request_id != request.request_id
            or interpretation.intent == Intent.OTHER
            or request.requester.identity_status != IdentityStatus.RESOLVED
        ):
            raise ValueError("escopo_investigativo_invalido")
        self.retrieval = retrieval
        self.request = request
        self.result = result
        self._grants = {}
        self._literals = tuple(
            mention
            for mention in interpretation.mentions
            if mention.status in (MentionStatus.AFFIRMED, MentionStatus.ALTERNATIVE)
            and mention.precision != Precision.INFERRED
        )

    def _grant(self, kind, value):
        for ref, existing in self._grants.items():
            if existing == (kind, value):
                return ref
        ref = secrets.token_urlsafe(24)
        self._grants[ref] = kind, value
        return ref

    def candidate_reference(self, candidate):
        """Chamado pelo backend para um candidato de resultado interno autenticado."""
        if not isinstance(candidate, PaymentCandidate):
            raise ValueError("candidato_invalido")
        if any(candidate == item for item in self.result.candidates):
            return self._grant("candidate", candidate.candidate_id)
        for ref, item in self._grants.items():
            if item == ("candidate", candidate.candidate_id):
                return ref
        raise ValueError("candidato_fora_do_escopo")

    def gap_reference(self, coverage, issue_id=None):
        if coverage not in self.result.coverage or coverage.query != "lacunas":
            raise ValueError("hipotese_fora_do_escopo")
        if issue_id is not None and issue_id not in coverage.issue_ids:
            raise ValueError("lacuna_fora_do_escopo")
        return self._grant("gap", (coverage, issue_id))

    def supplier_in_scope(self, ref, allowed_ids):
        grant = self._grants.get(ref)
        return grant is not None and grant[0] == "supplier" and grant[1] in allowed_ids

    def context(self, evidence_refs=()):
        if any(ref not in self._grants for ref in evidence_refs):
            raise ValueError("referencia_fora_do_escopo")
        return ToolContext(
            request_id=self.request.request_id,
            requester=self.request.requester,
            snapshot=self.result.snapshot,
            evidence_refs=tuple(evidence_refs),
        )

    def _check(self, ctx):
        if ctx != self.context(ctx.evidence_refs):
            raise ValueError("contexto_fora_do_escopo")

    def _reference(self, ctx, ref, kind):
        if ref not in ctx.evidence_refs or self._grants[ref][0] != kind:
            raise ValueError("referencia_fora_do_escopo")
        return self._grants[ref][1]

    def _snapshot(self, db):
        if snapshot_id(db) != self.result.snapshot:
            raise ValueError("snapshot_fora_do_escopo")

    def _values(self, field):
        for mention in self._literals:
            if mention.field == field:
                try:
                    yield normalize_clue(
                        field,
                        mention.literal,
                        mention.precision,
                        self.request.requester.local_reference_at.date(),
                    )
                except ValueError, OverflowError:
                    continue

    def _coverage(self, ctx, query, started, *, candidates=(), issues=(), criteria=()):
        return CoverageRecord(
            request_id=ctx.request_id,
            snapshot=ctx.snapshot,
            query=query,
            query_version=QUERY_VERSION,
            required=False,
            parameters=query_parameters(criteria),
            status=CoverageStatus.EXECUTED,
            candidate_count=len(candidates),
            candidate_ids=tuple(item.candidate_id for item in candidates),
            issue_ids=tuple(item.issue_id for item in issues),
            duration_ms=(time.perf_counter_ns() - started) // 1_000_000,
        )

    def buscar_evidencias(self, args: DocumentSearchArgs, ctx):
        self._check(ctx)
        started = time.perf_counter_ns()
        if not self.retrieval.document_search:
            raise ValueError("busca documental fora do perfil")
        criteria = tuple(
            Criterion(column, values)
            for clue, column in (
                (Clue.SUPPLIER, "supplier_name"),
                (Clue.TAX_ID, "supplier_id"),
                (Clue.DATE, "payment_date"),
                (Clue.AMOUNT, "amount_cents"),
            )
            if (values := tuple(self._values(clue)))
        )
        with self.retrieval.store.read() as db:
            self._snapshot(db)
            targets = documentary.make_targets(db, criteria, self.result.candidates)
            ids, defects = documentary.collect(
                db,
                targets,
                groups=documentary.make_groups(db, criteria, self.result.candidates),
                fields=frozenset(args.campos),
                expand=True,
                already_covered=(
                    item.source
                    for item in self.result.issues
                    if item.kind in (IssueKind.VERIFIED_DUPLICATE, IssueKind.UNPARSED_FRAGMENT)
                ),
            )
            known = {candidate.candidate_id for candidate in self.result.candidates}
            candidates, related = hydrate(db, ids - known, ())
        issues = tuple({item.issue_id: item for item in (*defects, *related)}.values())
        coverage = self._coverage(
            ctx, "investigacao_documental", started, candidates=candidates, issues=issues
        )
        return InternalToolResult(candidates=candidates, issues=issues, coverage=(coverage,))

    def resolver_fornecedor(self, args, ctx):
        self._check(ctx)
        started = time.perf_counter_ns()
        name_key = norm.name(args.mention)
        try:
            tax_key = norm.tax_id(args.mention)
        except ValueError:
            tax_key = None
        if name_key not in set(self._values(Clue.SUPPLIER)) and (
            not tax_key or tax_key not in set(self._values(Clue.TAX_ID))
        ):
            raise ValueError("fornecedor_sem_evidencia")
        with self.retrieval.store.read() as db:
            self._snapshot(db)
            _, exact = resolve_names(db, args.mention)
            _, approximate = resolve_names(db, args.mention, fuzzy=True)
        suppliers = tuple(
            SupplierHypothesis(supplier_id=supplier, evidence_ref=self._grant("supplier", supplier))
            for supplier in sorted(set(exact) | set(approximate))
        )
        coverage = self._coverage(
            ctx,
            "investigacao_fornecedor",
            started,
            criteria=(Criterion("supplier_name", (name_key,), exact),),
        )
        return InternalToolResult(suppliers=suppliers, coverage=(coverage,))

    def buscar_pagamentos(self, args, ctx):
        self._check(ctx)
        started = time.perf_counter_ns()
        criteria = []
        if args.protocol:
            protocol = norm.protocol(args.protocol)
            if protocol not in set(self._values(Clue.PROTOCOL)):
                raise ValueError("protocolo_sem_evidencia")
            criteria.append(Criterion("protocol", (protocol,)))
        if args.supplier_ref:
            supplier = self._reference(ctx, args.supplier_ref, "supplier")
            criteria.append(Criterion("supplier_id", (supplier,)))
        for low, high, field, column in (
            (args.from_date, args.to_date, Clue.DATE, "payment_date"),
            (args.min_cents, args.max_cents, Clue.AMOUNT, "amount_cents"),
        ):
            if low is not None:
                intervals = tuple(
                    value
                    for value in dict.fromkeys(self._values(field))
                    if (value.lower, value.upper) == (low, high)
                )
                if not intervals:
                    raise ValueError("intervalo_sem_evidencia")
                criteria.append(Criterion(column, intervals))
        with self.retrieval.store.read() as db:
            self._snapshot(db)
            ids = candidate_ids(db, criteria) | partial_candidates(db, criteria)
            gap_ids, auxiliary, source_issues = observable_defects(db, criteria, ids)
            candidates, issues = hydrate(db, ids | auxiliary, gap_ids)
        issues = tuple({item.issue_id: item for item in (*issues, *source_issues)}.values())
        for candidate in candidates:
            self._grant("candidate", candidate.candidate_id)
        coverage = self._coverage(
            ctx,
            "investigacao_pagamentos",
            started,
            candidates=candidates,
            issues=issues,
            criteria=criteria,
        )
        return InternalToolResult(candidates=candidates, issues=issues, coverage=(coverage,))

    def consultar_ocorrencias(self, args, ctx):
        self._check(ctx)
        started = time.perf_counter_ns()
        candidate = self._reference(ctx, args.candidate_ref, "candidate")
        with self.retrieval.store.read() as db:
            self._snapshot(db)
            candidates, issues = hydrate(db, {candidate}, ())
        coverage = self._coverage(
            ctx,
            "investigacao_ocorrencias",
            started,
            candidates=candidates,
            issues=issues,
        )
        return InternalToolResult(
            candidates=candidates,
            occurrences=candidates[0].occurrences,
            issues=issues,
            coverage=(coverage,),
        )

    def consultar_lacunas(self, args, ctx):
        self._check(ctx)
        started = time.perf_counter_ns()
        coverage, issue_id = self._reference(ctx, args.hypothesis_ref, "gap")
        issues = tuple(
            issue
            for issue in self.result.issues
            if issue.issue_id in coverage.issue_ids
            and (issue_id is None or issue.issue_id == issue_id)
        )
        with self.retrieval.store.read() as db:
            self._snapshot(db)
            verified = tuple(
                proof
                for issue in issues
                if (proof := verify_xml_duplicate(db, issue, investigate=True))
                and proof.kind == IssueKind.VERIFIED_DUPLICATE
            )
        found = tuple({item.issue_id: item for item in (*issues, *verified)}.values())
        audit = self._coverage(ctx, "investigacao_lacunas", started, issues=found)
        return InternalToolResult(issues=found, coverage=(audit,))
