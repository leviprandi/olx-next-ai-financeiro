"""Fábricas sintéticas para os testes do 1B (mocks dos contratos; sem dados reais)."""

from datetime import UTC, date, datetime

from olx_finance.contracts.interpretation import (
    Clue,
    Intent,
    InterpretedRequest,
    Mention,
    MentionStatus,
    Precision,
)
from olx_finance.contracts.request import Channel, IdentityStatus, Request, RequesterContext
from olx_finance.contracts.retrieval import (
    CoverageRecord,
    CoverageStatus,
    DataIssue,
    FieldFact,
    IssueKind,
    PaymentCandidate,
    PaymentOccurrence,
    Quality,
    RetrievalResult,
    SourceRef,
    SourceState,
)
from olx_finance.policy.directory import InMemoryDirectory

SNAPSHOT = "snap-1"
REFERENCE = datetime(2026, 12, 2, 15, tzinfo=UTC)

DIRECTORY = InMemoryDirectory(
    defaults={"forn-a": "CC-VEN-01", "forn-b": "CC-RH-02", "forn-sem-padrao": ""},
    owners={
        "CC-VEN-01": "Vendas",
        "CC-RH-02": "RH",
        "CC-FIN-01": "Finanças",
        "CC-OPS-01": "Operações",
    },
    names={"forn-a": "Aurora Pixel", "forn-b": "Bosque Lunar", "forn-c": "Cedro Solar"},
)


def requester(department="Vendas", status=IdentityStatus.RESOLVED) -> RequesterContext:
    resolved = status == IdentityStatus.RESOLVED
    return RequesterContext(
        channel=Channel.SLACK,
        sender_id="U-SINT" if resolved or status else None,
        reference_at=REFERENCE,
        identity_status=status,
        requester_id="pessoa-1" if resolved else None,
        department_id=department if resolved else None,
    )


def make_request(text="Preciso do comprovante SYN-1.", department="Vendas", rid="p1", status=None):
    return Request(
        request_id=rid,
        text=text,
        requester=requester(department, status or IdentityStatus.RESOLVED),
    )


def fact(value=None, quality=None, original=None):
    if quality is None:
        quality = Quality.PRESENT if value is not None else Quality.ORIGINAL_ABSENT
    return FieldFact(quality=quality, value=value, original=original)


def occurrence(
    oid="o1",
    protocol="SYN-1",
    supplier="forn-a",
    day=date(2026, 11, 20),
    cents=15000,
    center="CC-VEN-01",
    copy=1,
    state=SourceState.INTACT,
    file_id="arquivo-1.xml",
    center_quality=None,
    **overrides,
):
    data = dict(
        occurrence_id=oid,
        source=SourceRef(file_id=file_id, position=f"pos-{oid}", state=state),
        protocol=fact(protocol),
        supplier_id=fact(supplier),
        payment_date=fact(day),
        amount_cents=fact(cents),
        cost_center=fact(center, center_quality),
        copy_number=fact(copy),
    )
    data.update(overrides)
    return PaymentOccurrence(**data)


def candidate(cid="c1", occurrences=None, protocol="SYN-1", issue_ids=()):
    occurrences = occurrences or (occurrence(protocol=protocol),)
    return PaymentCandidate(
        candidate_id=cid,
        protocol=protocol,
        occurrences=tuple(occurrences),
        issue_ids=tuple(issue_ids),
    )


def coverage(status=CoverageStatus.EXECUTED, candidates=(), issue_ids=(), rid="p1", required=True):
    kwargs = {}
    if status == CoverageStatus.EXECUTED:
        kwargs = dict(
            candidate_count=len(candidates), candidate_ids=tuple(candidates), duration_ms=1
        )
    else:
        kwargs = dict(reason="motivo-sintetico")
    return CoverageRecord(
        request_id=rid,
        query="consulta",
        query_version="v1",
        required=required,
        parameters=(),
        status=status,
        snapshot=SNAPSHOT,
        issue_ids=tuple(issue_ids),
        **kwargs,
    )


def issue(iid="i1", kind=IssueKind.UNPARSED_FRAGMENT, scope=None, fields=()):
    return DataIssue(issue_id=iid, kind=kind, scope=scope, affected_fields=tuple(fields))


def retrieval(candidates=(), issues=(), covs=None, rid="p1"):
    ids = [c.candidate_id for c in candidates]
    covs = covs if covs is not None else (coverage(candidates=ids, rid=rid),)
    return RetrievalResult(
        request_id=rid,
        snapshot=SNAPSHOT,
        candidates=tuple(candidates),
        issues=tuple(issues),
        coverage=tuple(covs),
    )


def mention(
    field, literal, precision=Precision.EXACT, status=MentionStatus.AFFIRMED, evidence=None
):
    return Mention(
        field=field,
        literal=literal,
        evidence=evidence or literal,
        precision=precision,
        status=status,
    )


def interpretation(*mentions, intent=Intent.RECEIPT, ambiguities=()):
    present = {m.field for m in mentions}
    return InterpretedRequest(
        intent=intent,
        mentions=tuple(mentions),
        absent=tuple(c for c in Clue if c not in present),
        ambiguities=tuple(ambiguities),
    )


def by_protocol(protocol="SYN-1"):
    return interpretation(mention(Clue.PROTOCOL, protocol))
