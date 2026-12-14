import pytest

from olx_finance.contracts.interpretation import Ambiguity, Clue, Intent, MentionStatus, Precision
from olx_finance.contracts.policy import DecisionReason
from olx_finance.contracts.retrieval import CoverageStatus, IssueKind, Quality, SourceState
from olx_finance.contracts.verification import (
    CenterOrigin,
    IdentificationStatus,
    InvestigationReason,
)
from olx_finance.policy.verifier import DeterministicVerifier, VerificationError
from tests.p1b.helpers import (
    DIRECTORY,
    by_protocol,
    candidate,
    coverage,
    fact,
    interpretation,
    issue,
    make_request,
    mention,
    occurrence,
    retrieval,
)

verifier = DeterministicVerifier(DIRECTORY)
S = IdentificationStatus


def verify(interp, ret, request=None):
    result = verifier.verify(request or make_request(), interp, ret)
    result.verify_against(ret)
    return result


def test_unique_protocol_is_identified_with_selected_via():
    result = verify(by_protocol(), retrieval([candidate()]))
    assert result.status == S.IDENTIFIED and result.proven_boundary
    assert result.selected_occurrence_id == "o1"
    assert result.effective_center.origin == CenterOrigin.EXPLICIT


def test_supplier_only_is_insufficient_even_with_one_candidate():
    interp = interpretation(mention(Clue.SUPPLIER, "Aurora Pixel"))
    assert verify(interp, retrieval([candidate()])).status == S.INSUFFICIENT_INFORMATION


def test_non_receipt_intent_never_identifies():
    interp = interpretation(mention(Clue.PROTOCOL, "SYN-1"), intent=Intent.OTHER)
    assert verify(interp, retrieval([candidate()])).status == S.INSUFFICIENT_INFORMATION


def test_two_dimensions_suffice_without_protocol():
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel"),
        mention(Clue.AMOUNT, "R$ 150,00"),
    )
    assert verify(interp, retrieval([candidate()])).status == S.IDENTIFIED


def test_exact_amount_is_not_widened_to_nearest():
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel"), mention(Clue.AMOUNT, "R$ 150,01")
    )
    result = verify(interp, retrieval([candidate()]))
    assert result.status == S.CONCLUSIVE_ABSENCE  # nada de "mais próximo"


def test_approximate_amount_uses_half_unit_window():
    near = candidate(occurrences=(occurrence(cents=1_543_000),))
    far = candidate(
        "c2", occurrences=(occurrence("o2", "SYN-2", cents=1_546_000),), protocol="SYN-2"
    )
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel"),
        mention(Clue.AMOUNT, "15,4 mil", Precision.APPROXIMATE),
    )
    result = verify(interp, retrieval([near, far]))
    assert result.plausible_candidate_ids == ("c1",) and result.status == S.IDENTIFIED


def test_negative_cents_match_magnitude_in_request():
    c = candidate(occurrences=(occurrence(cents=-64010),))
    interp = interpretation(mention(Clue.PROTOCOL, "SYN-1"), mention(Clue.AMOUNT, "R$ 640,10"))
    assert verify(interp, retrieval([c])).status == S.IDENTIFIED


def test_relative_date_window_excludes_other_dates():
    inside = candidate(occurrences=(occurrence(day=__import__("datetime").date(2026, 11, 25)),))
    outside = candidate(
        "c2",
        occurrences=(occurrence("o2", "SYN-2", day=__import__("datetime").date(2026, 11, 1)),),
        protocol="SYN-2",
    )
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel"),
        mention(Clue.DATE, "semana passada", Precision.RELATIVE),
    )
    result = verify(interp, retrieval([inside, outside]))
    assert result.plausible_candidate_ids == ("c1",)


def test_ambiguous_when_two_plausible_and_no_false_uniqueness():
    a = candidate()
    b = candidate("c2", occurrences=(occurrence("o2", "SYN-2"),), protocol="SYN-2")
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel"), mention(Clue.AMOUNT, "R$ 150,00")
    )
    result = verify(interp, retrieval([a, b]))
    assert result.status == S.AMBIGUOUS and len(result.plausible_candidate_ids) == 2
    assert any(
        lead.reason == InvestigationReason.STRUCTURED_MATCH_CONFLICT for lead in result.leads
    )


def test_negated_and_corrected_protocol_are_excluded():
    old = candidate("c-old", occurrences=(occurrence("o-old", "SYN-1"),), protocol="SYN-1")
    new = candidate("c-new", occurrences=(occurrence("o-new", "SYN-2"),), protocol="SYN-2")
    interp = interpretation(
        mention(Clue.PROTOCOL, "SYN-1", status=MentionStatus.CORRECTED),
        mention(Clue.PROTOCOL, "SYN-2"),
    )
    assert verify(interp, retrieval([old, new])).selected_candidate_id == "c-new"


def test_interpretation_alternatives_without_protocol_ask_for_information():
    interp = interpretation(
        mention(Clue.SUPPLIER, "Aurora Pixel", status=MentionStatus.ALTERNATIVE),
        mention(Clue.SUPPLIER, "Bosque Lunar", status=MentionStatus.ALTERNATIVE),
        mention(Clue.AMOUNT, "R$ 150,00"),
        ambiguities=(Ambiguity(field=Clue.SUPPLIER, evidence="Aurora Pixel"),),
    )
    ret = retrieval([candidate()])
    result = verify(interp, ret)
    assert result.status == S.INSUFFICIENT_INFORMATION
    assert any(lead.reason == InvestigationReason.SUPPLIER_HYPOTHESES for lead in result.leads)


def test_conclusive_absence_requires_complete_coverage():
    assert verify(by_protocol("SYN-9"), retrieval([])).status == S.CONCLUSIVE_ABSENCE


def test_failed_required_query_is_inconclusive_not_absence():
    covs = (coverage(CoverageStatus.FAILED, issue_ids=("i1",)),)
    ret = retrieval([], issues=[issue("i1", IssueKind.LOOKUP_FAILURE)], covs=covs)
    result = verify(by_protocol("SYN-9"), ret)
    assert result.status == S.INCONCLUSIVE_DEFECT and result.gap_ids == ("i1",)


def test_missing_or_unregistered_coverage_fails_closed():
    with pytest.raises(VerificationError) as error:
        verify(by_protocol(), retrieval([candidate()], covs=()))
    assert error.value.reason == DecisionReason.TECHNICAL_FAILURE
    with pytest.raises(VerificationError):
        verify(by_protocol(), retrieval([candidate()], covs=(coverage(CoverageStatus.PENDING),)))


def test_unscoped_fragment_blocks_false_uniqueness_and_absence():
    ret = retrieval([candidate()], issues=[issue("i1", scope=None)])
    assert verify(by_protocol(), ret).status == S.INCONCLUSIVE_DEFECT
    ret = retrieval([], issues=[issue("i1", scope=None)])
    assert verify(by_protocol("SYN-9"), ret).status == S.INCONCLUSIVE_DEFECT


def test_provably_unrelated_defect_does_not_block():
    ret = retrieval([candidate()], issues=[issue("i1", scope="protocolo:OUTRO-77")])
    assert verify(by_protocol(), ret).status == S.IDENTIFIED


def test_material_conflict_on_candidate_blocks_identification():
    ret = retrieval(
        [candidate(issue_ids=("i1",))], issues=[issue("i1", IssueKind.MATERIAL_CONFLICT)]
    )
    result = verify(by_protocol(), ret)
    assert result.status == S.INCONCLUSIVE_DEFECT and result.conflict_ids == ("i1",)


# --- QDD-05: seleção de via --------------------------------------------------------


def test_second_via_is_preferred():
    first = occurrence("o1", copy=1, file_id="a.xml", cents=15000)
    second = occurrence("o2", copy=2, file_id="b.txt", cents=15000)
    result = verify(by_protocol(), retrieval([candidate(occurrences=(first, second))]))
    assert result.selected_occurrence_id == "o2"


def test_defective_second_via_never_falls_back_to_first_via():
    first = occurrence("o1", copy=1)
    second = occurrence("o2", copy=2, amount_cents=fact(None, Quality.PARSE_FAILED))
    ret = retrieval(
        [candidate(occurrences=(first, second), issue_ids=("i1",))],
        issues=[issue("i1", IssueKind.INVALID_FIELD, scope="protocolo:SYN-1")],
    )
    result = verify(by_protocol(), ret)
    assert result.status == S.INCONCLUSIVE_DEFECT and result.selected_occurrence_id is None
    # Sem defeito registrado, o contrato não permite expressar o impedimento: fail-closed.
    bad = retrieval([candidate(occurrences=(first, second))])
    with pytest.raises(VerificationError) as error:
        verify(by_protocol(), bad)
    assert error.value.reason == DecisionReason.QUALITY


def test_same_via_tie_is_stable_and_prefers_intact_over_recovered():
    recovered = occurrence("o-a", copy=2, state=SourceState.RECOVERED_VALIDATED)
    intact = occurrence("o-b", copy=2, state=SourceState.INTACT)
    one = verify(by_protocol(), retrieval([candidate(occurrences=(recovered, intact))]))
    two = verify(by_protocol(), retrieval([candidate(occurrences=(intact, recovered))]))
    assert one.selected_occurrence_id == two.selected_occurrence_id == "o-b"


def test_equal_copies_resolved_by_stable_order_not_input_order():
    a = occurrence("o-z", copy=2, file_id="a.xml")
    b = occurrence("o-a", copy=2, file_id="b.xml")
    r1 = verify(by_protocol(), retrieval([candidate(occurrences=(a, b))]))
    r2 = verify(by_protocol(), retrieval([candidate(occurrences=(b, a))]))
    assert r1.selected_occurrence_id == r2.selected_occurrence_id == "o-z"


def test_via_disagreement_creates_investigable_lead():
    first = occurrence("o1", copy=1, cents=15000)
    second = occurrence("o2", copy=2, cents=16000)
    result = verify(by_protocol(), retrieval([candidate(occurrences=(first, second))]))
    assert any(lead.reason == InvestigationReason.OCCURRENCE_DISAGREEMENT for lead in result.leads)


# --- R1 / AUT-02 ----------------------------------------------------------------------


def absent_center(state=SourceState.INTACT, quality=Quality.ORIGINAL_ABSENT, **kw):
    return occurrence(center=None, center_quality=quality, state=state, **kw)


def center_of(*occurrences, issues=()):
    ret = retrieval([candidate(occurrences=occurrences)], issues=issues)
    return verify(by_protocol(), ret).effective_center


def test_r1_legitimate_absence_uses_supplier_default():
    center = center_of(absent_center())
    assert (center.center_id, center.origin) == ("CC-VEN-01", CenterOrigin.DEFAULT)
    assert "fornecedor:forn-a" in center.evidence_refs


def test_r1_recovered_individually_validated_fragment_may_fallback():
    center = center_of(absent_center(state=SourceState.RECOVERED_VALIDATED))
    assert center.origin == CenterOrigin.DEFAULT


@pytest.mark.parametrize("quality", [Quality.PARSE_FAILED, Quality.UNKNOWN_TRUNCATED])
def test_r1_read_failure_or_truncation_never_falls_back(quality):
    center = center_of(absent_center(quality=quality))
    assert (center.center_id, center.origin) == (None, CenterOrigin.UNDETERMINED)


def test_r1_explicitly_invalid_center_never_falls_back():
    center = center_of(absent_center(quality=Quality.INVALID))
    assert center.origin == CenterOrigin.UNDETERMINED


def test_r1_quarantined_source_cannot_be_the_selected_via():
    with pytest.raises(VerificationError):
        center_of(absent_center(state=SourceState.QUARANTINED))


def test_r1_no_default_for_supplier_is_undetermined():
    center = center_of(absent_center(supplier="forn-sem-padrao"))
    assert center.origin == CenterOrigin.UNDETERMINED


def test_r1_peer_occurrence_explicit_center_beats_hypothetical_default():
    missing = absent_center(oid="o1", copy=2)
    explicit = occurrence("o2", copy=1, center="CC-OPS-01")  # difere do padrão hipotético
    center = center_of(missing, explicit)
    assert (center.center_id, center.origin) == ("CC-OPS-01", CenterOrigin.EXPLICIT)


def test_r1_peers_with_conflicting_explicit_centers_fail_closed():
    missing = absent_center(oid="o1", copy=3)
    a = occurrence("o2", copy=2, center="CC-OPS-01")
    b = occurrence("o3", copy=1, center="CC-FIN-01")
    with pytest.raises(VerificationError) as error:
        center_of(missing, a, b)
    assert error.value.reason == DecisionReason.CONFLICT


def test_r1_normalizes_only_unambiguous_representations():
    center = center_of(occurrence(center="cc ven 01"))
    assert center.center_id == "CC-VEN-01"
    assert center_of(occurrence(center="vendas?")).origin == CenterOrigin.UNDETERMINED
