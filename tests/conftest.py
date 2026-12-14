from datetime import UTC, date, datetime

import pytest

from olx_finance.contracts.request import Channel, IdentityStatus, Request, RequesterContext
from olx_finance.contracts.retrieval import (
    CoverageRecord,
    CoverageStatus,
    FieldFact,
    PaymentCandidate,
    PaymentOccurrence,
    Quality,
    RetrievalResult,
    SourceRef,
    SourceState,
)

SNAPSHOT = "snapshot-fixture-v1"


@pytest.fixture
def request_model():
    return Request(
        request_id="pedido-sintetico",
        text="Preciso do comprovante SYN-PG-1.",
        requester=RequesterContext(
            channel=Channel.SLACK,
            sender_id="remetente-ficticio",
            reference_at=datetime(2026, 12, 2, tzinfo=UTC),
            identity_status=IdentityStatus.RESOLVED,
            requester_id="pessoa-ficticia",
            department_id="area-ficticia",
        ),
    )


@pytest.fixture
def retrieval_result(request_model):
    occurrence = PaymentOccurrence(
        occurrence_id="ocorrencia-sintetica",
        source=SourceRef(file_id="fixture-txt", position="linha-1", state=SourceState.INTACT),
        protocol=FieldFact[str](quality=Quality.PRESENT, value="SYN-PG-1"),
        supplier_id=FieldFact[str](quality=Quality.PRESENT, value="fornecedor-fixture"),
        payment_date=FieldFact[date](quality=Quality.PRESENT, value=date(2026, 12, 1)),
        amount_cents=FieldFact[int](quality=Quality.PRESENT, value=-64010),
        cost_center=FieldFact[str](quality=Quality.ORIGINAL_EMPTY, original=""),
        copy_number=FieldFact[int](quality=Quality.PRESENT, value=2),
    )
    candidate = PaymentCandidate(
        candidate_id="candidato-sintetico",
        protocol="SYN-PG-1",
        occurrences=(occurrence,),
    )
    record = CoverageRecord(
        request_id=request_model.request_id,
        query="busca_protocolo",
        query_version="v1",
        snapshot=SNAPSHOT,
        required=True,
        parameters=(),
        status=CoverageStatus.EXECUTED,
        candidate_count=1,
        candidate_ids=(candidate.candidate_id,),
        duration_ms=1,
    )
    return RetrievalResult(
        request_id=request_model.request_id,
        snapshot=SNAPSHOT,
        candidates=(candidate,),
        issues=(),
        coverage=(record,),
    )
