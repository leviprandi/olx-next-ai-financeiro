import json

import pytest
from pydantic import ValidationError

from evaluation.benchmark import CompactInterpretation
from olx_finance.contracts.interpretation import Clue, Intent, InterpretedRequest
from olx_finance.contracts.policy import (
    CSV_HEADER,
    Action,
    AuthorizationResult,
    AuthorizationStatus,
    DecisionReason,
    DecisionResult,
    EvaluationReferences,
    PredictionRow,
)
from olx_finance.contracts.retrieval import CoverageRecord, FieldFact, Quality
from olx_finance.contracts.tools import (
    ARGUMENT_MODELS,
    AuthorizedSummary,
    LLMSummary,
    OccurrenceArgs,
    ToolContext,
    ToolName,
    project_tool_view,
)
from olx_finance.contracts.verification import (
    CenterOrigin,
    EffectiveCenter,
    IdentificationResult,
    IdentificationStatus,
)


def test_interface_works_with_synthetic_mocks(request_model, retrieval_result):
    class MockRetrieval:
        def retrieve(self, request, interpretation):
            assert request.request_id == retrieval_result.request_id
            assert interpretation.intent == Intent.RECEIPT
            return retrieval_result

    class MockVerifier:
        def verify(self, request, interpretation, retrieval):
            candidate = retrieval.candidates[0]
            result = IdentificationResult(
                request_id=request.request_id,
                snapshot=retrieval.snapshot,
                status=IdentificationStatus.IDENTIFIED,
                plausible_candidate_ids=(candidate.candidate_id,),
                proven_boundary=True,
                selected_candidate_id=candidate.candidate_id,
                selected_occurrence_id=candidate.occurrences[0].occurrence_id,
                effective_center=EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED),
            )
            result.verify_against(retrieval)
            return result

    interpreted = CompactInterpretation.model_validate_json(
        '{"i":"comprovante","m":[{"f":"protocolo","l":"SYN-PG-1"}]}'
    ).expand(request_model.text)
    retrieval = MockRetrieval().retrieve(request_model, interpreted)
    identification = MockVerifier().verify(request_model, interpreted, retrieval)
    assert identification.selected_occurrence_id == "ocorrencia-sintetica"
    assert retrieval.candidates[0].occurrences[0].amount_cents.value == -64010
    assert request_model.requester.local_reference_at.day == 1
    assert set(interpreted.absent) == set(Clue) - {Clue.PROTOCOL}


@pytest.mark.parametrize(
    "literal,evidence",
    [
        ("SYN-PG-2", "SYN-PG-2"),
        ("SYN-PG-1", "frase sem a menção"),
    ],
)
def test_reject_invented_evidence(request_model, literal, evidence):
    encoded = json.dumps(
        {
            "i": "comprovante",
            "m": [{"f": "protocolo", "l": literal, "e": evidence}],
        }
    )
    with pytest.raises(ValueError):
        CompactInterpretation.model_validate_json(encoded).expand(request_model.text)


def test_model_cannot_supply_authorization():
    with pytest.raises(ValidationError):
        InterpretedRequest.model_validate_json(
            json.dumps(
                {
                    "intent": Intent.RECEIPT,
                    "mentions": [],
                    "absent": list(Clue),
                    "ambiguities": [],
                    "autorizacao": "permitida",
                }
            )
        )


def test_reject_value_on_parse_failure_and_noninteger_formats():
    with pytest.raises(ValidationError):
        FieldFact[int](quality=Quality.PARSE_FAILED, value=0)
    with pytest.raises(ValidationError):
        FieldFact[int].model_validate_json('{"quality":"present","value":123.4}')


def test_incomplete_coverage_does_not_claim_empty_success():
    with pytest.raises(ValidationError):
        CoverageRecord.model_validate_json("""{
          "request_id":"p1","query":"protocolo","query_version":"1","parameters":[],
          "required":true,"status":"falhou","snapshot":"s1","candidate_count":0
        }""")


@pytest.mark.parametrize(
    "payload",
    (
        '{"candidate_ref":"sintetico","requester_id":"forjado"}',
        '{"candidate_ref":12}',
        '{"candidate_ref":"   "}',
        '{"shell":"ls"}',
    ),
)
def test_tool_arguments_are_closed(payload):
    with pytest.raises(ValidationError):
        ARGUMENT_MODELS[ToolName.LOOKUP_OCCURRENCES].model_validate_json(payload)
    assert OccurrenceArgs.model_validate_json('{"candidate_ref":"sintetico"}').candidate_ref


def test_only_scoped_allowed_summaries_enter_model_view(request_model, retrieval_result):
    ctx = ToolContext(
        request_id=request_model.request_id,
        requester=request_model.requester,
        snapshot=retrieval_result.snapshot,
        evidence_refs=(),
    )
    entries = tuple(
        AuthorizedSummary(
            candidate_id="candidato-fixture",
            summary=LLMSummary(candidate_ref=reference, payment_date=None, amount_cents=100),
            authorization=AuthorizationResult(
                request_id=request_id,
                snapshot=ctx.snapshot,
                candidate_id="candidato-fixture",
                status=status,
                reason="motivo-sintetico",
            ),
        )
        for reference, request_id, status in (
            ("autorizado", ctx.request_id, AuthorizationStatus.ALLOWED),
            ("negado", ctx.request_id, AuthorizationStatus.DENIED),
            ("incerto", ctx.request_id, AuthorizationStatus.INDETERMINATE),
            ("escopo-alheio", "outro-pedido", AuthorizationStatus.ALLOWED),
        )
    )
    view = project_tool_view(ctx, entries)
    assert view.model_dump(mode="json") == {
        "summaries": [{"candidate_ref": "autorizado", "payment_date": None, "amount_cents": 100}]
    }
    assert project_tool_view(ctx, entries[1:]).model_dump() == {"summaries": ()}


def test_proven_boundary_and_internal_reference_invariants(retrieval_result):
    center = EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED)
    fields = dict(
        request_id=retrieval_result.request_id,
        snapshot=retrieval_result.snapshot,
        status=IdentificationStatus.IDENTIFIED,
        effective_center=center,
        plausible_candidate_ids=("faltante",),
        selected_candidate_id="faltante",
    )
    with pytest.raises(ValidationError):
        IdentificationResult(**fields, proven_boundary=False)
    result = IdentificationResult(**fields, proven_boundary=True)
    with pytest.raises(ValueError):
        result.verify_against(retrieval_result)


def test_r2_artifact_and_csv_safety():
    decision = DecisionResult(
        request_id="SYN-1",
        action=Action.ESCALATE,
        reason=DecisionReason.ACCESS_UNDETERMINED,
        references=EvaluationReferences(protocols=("SYN-PG-1",)),
    )
    row = PredictionRow(
        Id_pedido=decision.request_id,
        acao=decision.action,
        Protocolo=decision.references.protocols[0],
        Arquivo="",
        Justificativa=decision.reason.value,
        resposta_rascunho="O Financeiro retornará.",
    )
    assert tuple(row.model_dump()) == CSV_HEADER
    for invalid in ("=1+1", "  @SOMA(1)", "\ufeff+1", "|", "..."):
        with pytest.raises(ValidationError):
            PredictionRow.model_validate({**row.model_dump(), "Protocolo": invalid})
    with pytest.raises(ValidationError):
        DecisionResult(
            request_id="SYN-1",
            action=Action.ESCALATE,
            reason=DecisionReason.INVALID_IDENTITY,
            references=decision.references,
        )
