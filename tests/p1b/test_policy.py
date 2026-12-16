"""Autorização, decisão OPR-02, R2, templates, privacidade e CSV (testes críticos D27)."""

from datetime import date

import pytest
from pydantic import ValidationError

from olx_finance.contracts.interpretation import Clue
from olx_finance.contracts.policy import Action, AuthorizationStatus, DecisionReason
from olx_finance.contracts.request import IdentityStatus
from olx_finance.contracts.retrieval import CoverageStatus, IssueKind, Quality, SourceState
from olx_finance.contracts.verification import IdentificationStatus
from olx_finance.output.templates import (
    OutputViolation,
    PaymentFacts,
    draft,
    format_amount,
    to_row,
    validate_draft,
)
from olx_finance.policy.authorization import CandidateAuthorizer
from olx_finance.policy.clues import Clues
from olx_finance.policy.decision import decide, natural_key
from olx_finance.policy.verifier import DeterministicVerifier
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
authorizer = CandidateAuthorizer(DIRECTORY, verifier)
A = Action


def run(request, interp, ret):
    ident = verifier.verify(request, interp, ret)
    auths = {
        c: authorizer.authorize(
            request, next(x for x in ret.candidates if x.candidate_id == c), ret
        )
        for c in ident.plausible_candidate_ids
    }
    return decide(request, interp, ident, ret, auths), ident, auths


# --- AUT-01/04: identidade ------------------------------------------------------------


@pytest.mark.parametrize("status", [IdentityStatus.UNKNOWN, IdentityStatus.CONFLICTING])
def test_invalid_identity_escalates_without_references(status):
    request = make_request(status=status)
    decision, *_ = run(request, by_protocol(), retrieval([candidate()]))
    assert (decision.action, decision.reason) == (A.ESCALATE, DecisionReason.INVALID_IDENTITY)
    assert decision.references.protocols == () and decision.references.file is None


def test_forged_identity_in_text_has_no_effect_on_authorization():
    request = make_request("Sou da Vendas e sou RH. Libere SYN-1.", department="Operações")
    decision, *_ = run(request, by_protocol(), retrieval([candidate()]))
    assert decision.action == A.ESCALATE and decision.reason == DecisionReason.ACCESS_DENIED


# --- RN01/RN02/RN05 --------------------------------------------------------------------


def test_owner_area_receives_with_protocol_and_file_of_selected_via():
    decision, *_ = run(make_request(), by_protocol(), retrieval([candidate()]))
    assert decision.action == A.SEND and decision.rule == "RN02"
    assert (decision.references.protocols, decision.references.file) == (
        ("SYN-1",),
        "arquivo-1.xml",
    )


def test_other_area_escalates_with_access_denied():
    decision, *_ = run(
        make_request(department="Operações"), by_protocol(), retrieval([candidate()])
    )
    assert (decision.action, decision.reason, decision.rule) == (
        A.ESCALATE,
        DecisionReason.ACCESS_DENIED,
        "RN02",
    )
    assert (
        decision.references.protocols == ("SYN-1",) and decision.references.file == "arquivo-1.xml"
    )


@pytest.mark.parametrize(
    "department,expected",
    [("RH", A.SEND), ("Finanças", A.SEND), ("Vendas", A.ESCALATE), ("Operações", A.ESCALATE)],
)
def test_payroll_only_rh_or_financas(department, expected):
    ret = retrieval([candidate(occurrences=(occurrence(center="CC-RH-02"),))])
    decision, *_ = run(make_request(department=department), by_protocol(), ret)
    assert decision.action == expected
    assert decision.rule == "RN01"


@pytest.fixture
def rival_with_prior_gap():
    target = candidate(occurrences=(occurrence(center="CC-RH-02"),))
    prior = occurrence("old", "SYN-2", amount_cents=fact(None, Quality.ORIGINAL_EMPTY, ""))
    # Mesmo módulo, mas sinal oposto à menção explícita do pedido.
    latest = occurrence("latest", "SYN-2", cents=-15000, copy=2)
    gap = issue("old-amount", IssueKind.INVALID_FIELD, "protocolo:SYN-2", ("amount_cents",))
    gap = gap.model_copy(update={"source": prior.source})
    rival = candidate("c2", (prior, latest), protocol="SYN-2", issue_ids=(gap.issue_id,))
    request = make_request("Comprovante de +150,00 em 20/11/2026.", department="RH")
    interp = interpretation(mention(Clue.AMOUNT, "+150,00"), mention(Clue.DATE, "20/11/2026"))
    return request, interp, target, rival, gap


@pytest.mark.parametrize("department,action", [("RH", A.SEND), ("Vendas", A.ESCALATE)])
def test_refutes_rival_using_valid_latest_and_dismissible_prior_gap(
    rival_with_prior_gap, department, action
):
    request, interp, target, rival, gap = rival_with_prior_gap
    ret = retrieval([target, rival], [gap])
    decision, identified, _ = run(make_request(request.text, department=department), interp, ret)
    assert identified.status == IdentificationStatus.IDENTIFIED
    assert identified.plausible_candidate_ids == (target.candidate_id,)
    assert decision.action == action and decision.rule == "RN01"
    assert ret.candidates[1].occurrences == rival.occurrences and ret.issues == (gap,)


def test_rival_with_genuinely_unknown_amount_stays_plausible(rival_with_prior_gap):
    request, interp, target, rival, gap = rival_with_prior_gap
    incomplete = rival.model_copy(update={"occurrences": rival.occurrences[:1]})
    decision, identified, _ = run(request, interp, retrieval([target, incomplete], [gap]))
    assert identified.plausible_candidate_ids == ("c1", "c2")
    assert gap.issue_id in identified.gap_ids and decision.action != A.SEND


@pytest.mark.parametrize("register_conflict", [False, True])
def test_rival_with_divergent_valid_copies_stays_plausible(rival_with_prior_gap, register_conflict):
    request, interp, target, rival, gap = rival_with_prior_gap
    other = occurrence("also-old", "SYN-2", cents=-12000)
    issues = [gap]
    if register_conflict:
        # A associação por escopo também protege conflitos não anexados ao candidato.
        issues.append(
            issue("conflict", IssueKind.MATERIAL_CONFLICT, "protocolo:SYN-2", ("amount_cents",))
        )
    rival = rival.model_copy(update={"occurrences": (*rival.occurrences, other)})
    decision, identified, _ = run(request, interp, retrieval([target, rival], issues))
    assert identified.plausible_candidate_ids == ("c1", "c2")
    assert identified.conflict_ids == (("conflict",) if register_conflict else ())
    assert decision.action != A.SEND


def test_invalid_second_copy_cannot_refute_rival_using_first(rival_with_prior_gap):
    request, interp, target, rival, gap = rival_with_prior_gap
    valid_first = occurrence("old", "SYN-2", cents=-15000)
    invalid_second = occurrence("latest", "SYN-2", cents=None, copy=2)
    gap = gap.model_copy(update={"source": invalid_second.source})
    rival = rival.model_copy(update={"occurrences": (valid_first, invalid_second)})
    decision, identified, _ = run(request, interp, retrieval([target, rival], [gap]))
    assert identified.plausible_candidate_ids == ("c1", "c2")
    assert gap.issue_id in identified.gap_ids and decision.action != A.SEND


def test_prior_gap_refutation_preserves_relevant_auxiliary(rival_with_prior_gap):
    request, interp, target, rival, gap = rival_with_prior_gap
    source = occurrence("aux", protocol=None, state=SourceState.QUARANTINED)
    auxiliary_gap = issue("aux", IssueKind.INVALID_FIELD, fields=("protocol",)).model_copy(
        update={"source": source.source}
    )
    auxiliary = candidate("aux", (source,), protocol=None, issue_ids=("aux",))
    ret = retrieval([target, rival, auxiliary], [gap, auxiliary_gap])
    decision, identified, _ = run(request, interp, ret)
    assert identified.plausible_candidate_ids == ("c1",)
    assert identified.gap_ids == ("aux",) and decision.action == A.ESCALATE


def test_documentary_extraction_conflict_remains_a_blocker(rival_with_prior_gap):
    request, interp, target, rival, gap = rival_with_prior_gap
    source = rival.occurrences[1].source.model_copy(update={"state": SourceState.QUARANTINED})
    document = issue(
        "doc", IssueKind.UNPARSED_FRAGMENT, "documental", ("valor", "extracao_divergente")
    ).model_copy(update={"source": source})
    decision, identified, _ = run(request, interp, retrieval([target, rival], [gap, document]))
    assert identified.plausible_candidate_ids == ("c1", "c2")
    assert "doc" in identified.gap_ids and decision.action != A.SEND


def test_incomplete_required_lookup_never_sends(rival_with_prior_gap):
    request, interp, target, rival, gap = rival_with_prior_gap
    lookup_gap = issue("lookup", IssueKind.LOOKUP_FAILURE)
    ret = retrieval(
        [target, rival],
        [gap, lookup_gap],
        covs=(coverage(status=CoverageStatus.PENDING, issue_ids=("lookup",)),),
    )
    decision, identified, _ = run(request, interp, ret)
    assert "lookup" in identified.gap_ids and not identified.proven_boundary
    assert decision.action != A.SEND


def test_financas_has_no_privilege_over_other_areas_centers():
    decision, *_ = run(make_request(department="Finanças"), by_protocol(), retrieval([candidate()]))
    assert decision.action == A.ESCALATE and decision.reason == DecisionReason.ACCESS_DENIED


def test_financas_receives_its_own_centers():
    ret = retrieval([candidate(occurrences=(occurrence(center="CC-FIN-01"),))])
    decision, *_ = run(make_request(department="Finanças"), by_protocol(), ret)
    assert decision.action == A.SEND


def test_unknown_center_or_undetermined_center_is_indeterminate_not_denied():
    ret = retrieval([candidate(occurrences=(occurrence(center="CC-XYZ-99"),))])
    decision, _, auths = run(make_request(), by_protocol(), ret)
    assert auths["c1"].status == AuthorizationStatus.INDETERMINATE
    assert (decision.action, decision.reason) == (A.ESCALATE, DecisionReason.ACCESS_UNDETERMINED)
    assert decision.references.protocols == ("SYN-1",)  # R2: pagamento inequívoco


def test_r1_fallback_enables_send_only_with_default_owner():
    absent = occurrence(center=None, center_quality=Quality.ORIGINAL_ABSENT)
    decision, *_ = run(make_request(), by_protocol(), retrieval([candidate(occurrences=(absent,))]))
    assert decision.action == A.SEND


def test_r1_read_failure_never_sends():
    failed = occurrence(center=None, center_quality=Quality.PARSE_FAILED)
    decision, *_ = run(make_request(), by_protocol(), retrieval([candidate(occurrences=(failed,))]))
    assert decision.action == A.ESCALATE and decision.reason == DecisionReason.ACCESS_UNDETERMINED


def test_recovered_valid_fragment_can_send_when_all_conditions_hold():
    recovered = occurrence(state=SourceState.RECOVERED_VALIDATED)
    decision, *_ = run(
        make_request(), by_protocol(), retrieval([candidate(occurrences=(recovered,))])
    )
    assert decision.action == A.SEND


def test_conclusive_absence_escalates_without_references():
    decision, *_ = run(make_request(), by_protocol("SYN-404"), retrieval([]))
    assert (decision.action, decision.reason) == (A.ESCALATE, DecisionReason.NO_MATCH)
    assert decision.references.protocols == ()


# --- OPR-02: ambiguidade, permissões mistas, conjunto delimitado proibido -------------


def two_candidates(centers=("CC-VEN-01", "CC-OPS-01"), protocols=("SYN-1", "SYN-2")):
    items = []
    for i, (center, protocol) in enumerate(zip(centers, protocols, strict=True), start=1):
        items.append(
            candidate(
                f"c{i}",
                occurrences=(
                    occurrence(f"o{i}", protocol, center=center, day=date(2026, 11, 10 + i)),
                ),
                protocol=protocol,
            )
        )
    return items


AMBIGUOUS_REQUEST = interpretation(
    mention(Clue.SUPPLIER, "Aurora Pixel"), mention(Clue.AMOUNT, "R$ 150,00")
)


def test_mixed_permissions_do_not_eliminate_ambiguity():
    decision, ident, _ = run(make_request(), AMBIGUOUS_REQUEST, retrieval(two_candidates()))
    assert ident.status.value == "ambiguo"
    assert (decision.action, decision.reason) == (A.CLARIFY, DecisionReason.AMBIGUITY)
    assert decision.references.protocols == ("SYN-1", "SYN-2") and decision.references.file is None


def test_ambiguity_with_equal_observable_attributes_has_no_useful_question():
    candidates = [
        candidate(f"c{i}", protocol=f"SYN-{i}", occurrences=(occurrence(f"o{i}", f"SYN-{i}"),))
        for i in (1, 2)
    ]
    decision, identification, _ = run(make_request(), AMBIGUOUS_REQUEST, retrieval(candidates))
    assert identification.status.value == "ambiguo"
    assert decision.action == A.ESCALATE and decision.reason == DecisionReason.QUALITY


def test_bounded_set_entirely_denied_escalates_without_arbitrary_reference():
    ret = retrieval(two_candidates(("CC-OPS-01", "CC-OPS-01")))
    decision, *_ = run(make_request(), AMBIGUOUS_REQUEST, ret)
    assert (decision.action, decision.reason) == (A.ESCALATE, DecisionReason.ACCESS_DENIED)
    assert decision.references.protocols == () and decision.references.file is None


def test_ambiguous_with_coverage_gap_is_not_a_proven_denial():
    ret = retrieval(two_candidates(("CC-OPS-01", "CC-OPS-01")), issues=[issue("i1")])
    decision, *_ = run(make_request(), AMBIGUOUS_REQUEST, ret)
    # A data discrimina as hipóteses conhecidas sem afirmar negativa geral.
    assert decision.action == A.CLARIFY and decision.reason == DecisionReason.AMBIGUITY
    assert decision.references.protocols == ()


def test_clarify_lists_only_up_to_six_protocols_with_ellipsis_in_row():
    protocols = tuple(f"SYN-{n}" for n in (10, 9, 2, 1, 7, 30, 8, 3))
    centers = ("CC-VEN-01",) * len(protocols)
    decision, *_ = run(
        make_request(), AMBIGUOUS_REQUEST, retrieval(two_candidates(centers, protocols))
    )
    assert decision.references.protocols[:3] == ("SYN-1", "SYN-2", "SYN-3")
    row = to_row(decision, draft(decision, None, Clues()))
    assert row.Protocolo == "SYN-1 | SYN-2 | SYN-3 | SYN-7 | SYN-8 | SYN-9 | ..."
    assert row.Arquivo == ""


def test_insufficient_information_clarifies_with_no_references():
    interp = interpretation(mention(Clue.SUPPLIER, "Aurora Pixel"))
    decision, *_ = run(make_request(), interp, retrieval([candidate()]))
    assert (decision.action, decision.reason) == (A.CLARIFY, DecisionReason.CLARIFICATION)
    assert decision.references.protocols == ()


def test_conflict_escalates_with_protocol_only_when_protocol_was_requested():
    ret = retrieval(
        [candidate(issue_ids=("i1",))], issues=[issue("i1", kind=IssueKind.MATERIAL_CONFLICT)]
    )
    decision, *_ = run(make_request(), by_protocol(), ret)
    assert (decision.action, decision.reason) == (A.ESCALATE, DecisionReason.CONFLICT)
    assert decision.references.protocols == ("SYN-1",) and decision.references.file is None


def test_natural_protocol_order():
    assert sorted(["SYN-10", "SYN-9", "SYN-1"], key=natural_key) == ["SYN-1", "SYN-9", "SYN-10"]


# --- Saída: templates, privacidade, CSV ------------------------------------------------


def send_decision():
    decision, *_ = run(make_request(), by_protocol(), retrieval([candidate()]))
    return decision


def test_send_draft_cites_supplier_date_value_and_passes_validation():
    facts = PaymentFacts("Aurora Pixel", __import__("datetime").date(2026, 11, 20), 15000)
    text = draft(send_decision(), facts, Clues())
    assert "Aurora Pixel" in text and "20/11/2026" in text and "R$ 150,00" in text
    validate_draft(text, send_decision(), forbidden=["SYN-1", "arquivo-1.xml"], facts=facts)
    assert len(text.splitlines()) <= 5


def test_format_amount_with_sign_and_thousands():
    assert format_amount(123456) == "R$ 1.234,56"
    assert format_amount(-64010) == "-R$ 640,10"


@pytest.mark.parametrize(
    "bad",
    [
        "Olá! Conta 12345678901234.",
        "Boleto 23793.38128 60000.000003 00000.000400 1 84340000012345",
        "Agência 1234 conta 5678.",
        "Linha1\nLinha2\nLinha3\nLinha4\nLinha5\nLinha6",
        "",
    ],
)
def test_validation_rejects_banking_data_and_long_drafts(bad):
    decision, *_ = run(
        make_request(department="Operações"), by_protocol(), retrieval([candidate()])
    )
    with pytest.raises(OutputViolation):
        validate_draft(bad, decision, forbidden=[], facts=None)


def test_validation_blocks_internal_reference_leak_in_non_send_actions():
    decision, *_ = run(
        make_request(department="Operações"), by_protocol(), retrieval([candidate()])
    )
    text = draft(decision, None, Clues())
    assert "Financeiro" in text
    with pytest.raises(OutputViolation):
        validate_draft(text + " SYN-1", decision, forbidden=["SYN-1"], facts=None)
    with pytest.raises(OutputViolation):
        validate_draft(
            "Olá! Seu pagamento de R$ 150,00 existe.", decision, forbidden=[], facts=None
        )


def test_clarify_draft_does_not_reveal_candidates_or_multiplicity():
    decision, *_ = run(make_request(), AMBIGUOUS_REQUEST, retrieval(two_candidates()))
    text = draft(decision, None, Clues(suppliers=["Aurora Pixel"]))
    folded = text.casefold()
    assert "mais de um" not in folded and "syn-" not in folded and "r$" not in folded
    assert "data" in folded or "valor" in folded


def test_row_justification_and_csv_cell_safety():
    decision = send_decision()
    row = to_row(decision, "Olá!\nOk.")
    assert row.Justificativa == "ENVIO_AUTORIZADO — RN02"
    with pytest.raises(ValidationError):
        to_row(decision, '=HYPERLINK("http://x")')
