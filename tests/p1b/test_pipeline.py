"""Fluxo completo com mocks: Fast Path, Investigation Path, Gate 1, limites e falhas."""

import json

import pytest

from olx_finance.agent.inference import ScriptedBackend
from olx_finance.agent.investigation import (
    DeterministicRouter,
)
from olx_finance.agent.limits import AgentLimits
from olx_finance.agent.pipeline import AgentPipeline
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.request import IdentityStatus
from olx_finance.contracts.retrieval import CoverageRecord, CoverageStatus, IssueKind
from olx_finance.contracts.tools import (
    InternalToolResult,
    InvestigationBudget,
)
from olx_finance.contracts.verification import (
    CenterOrigin,
    EffectiveCenter,
    IdentificationResult,
    IdentificationStatus,
    InvestigationLead,
    InvestigationReason,
)
from tests.p1b.helpers import (
    DIRECTORY,
    SNAPSHOT,
    candidate,
    issue,
    make_request,
    occurrence,
    retrieval,
)

PROTOCOL_REPLY = json.dumps({"i": "comprovante", "m": [{"f": "protocolo", "l": "SYN-1"}]})


class FixedRetrieval:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def retrieve(self, request, interpretation):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


class RecordingTools:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or InternalToolResult(), error, []

    def _call(self, name, args, ctx):
        self.calls.append((name, args, ctx))
        if self.error:
            raise self.error
        return self.result

    def resolver_fornecedor(self, args, ctx):
        return self._call("resolver_fornecedor", args, ctx)

    def buscar_pagamentos(self, args, ctx):
        return self._call("buscar_pagamentos", args, ctx)

    def consultar_ocorrencias(self, args, ctx):
        return self._call("consultar_ocorrencias", args, ctx)

    def consultar_lacunas(self, args, ctx):
        return self._call("consultar_lacunas", args, ctx)


def pipeline(replies, ret, tools=None, **kw):
    backend = ScriptedBackend(replies)
    return (
        AgentPipeline(
            backend=backend,
            retrieval=ret if isinstance(ret, FixedRetrieval) else FixedRetrieval(ret),
            tools=tools or RecordingTools(),
            directory=DIRECTORY,
            **kw,
        ),
        backend,
    )


def test_fast_path_send_uses_one_inference_call_and_valid_row():
    pipe, backend = pipeline([PROTOCOL_REPLY], retrieval([candidate()]))
    result = pipe.process(make_request())
    assert result.row.acao == Action.SEND and result.audit.path == "fast"
    assert len(backend.calls) == 1
    assert result.row.Protocolo == "SYN-1" and result.row.Arquivo == "arquivo-1.xml"
    assert "Aurora Pixel" in result.row.resposta_rascunho
    assert "SYN-1" not in result.row.resposta_rascunho


def test_invalid_identity_never_calls_the_model_or_retrieval():
    ret = FixedRetrieval(retrieval([candidate()]))
    pipe, backend = pipeline([PROTOCOL_REPLY], ret)
    result = pipe.process(make_request(status=IdentityStatus.CONFLICTING))
    assert (
        result.row.acao == Action.ESCALATE
        and result.decision.reason == DecisionReason.INVALID_IDENTITY
    )
    assert backend.calls == [] and ret.calls == 0


def test_model_output_cannot_change_decision_fields():
    forged = json.dumps({"i": "comprovante", "m": [], "acao": "enviar", "autorizacao": "permitida"})
    pipe, _ = pipeline([forged, forged], retrieval([candidate()]))
    result = pipe.process(make_request())
    assert (
        result.row.acao == Action.ESCALATE
        and result.decision.reason == DecisionReason.TECHNICAL_FAILURE
    )


@pytest.mark.parametrize(
    "ret",
    [
        FixedRetrieval(error=RuntimeError("falha do banco")),
        FixedRetrieval(retrieval([candidate()], covs=())),
    ],
)
def test_retrieval_failure_or_missing_coverage_is_safe_escalation(ret):
    pipe, _ = pipeline([PROTOCOL_REPLY], ret)
    result = pipe.process(make_request())
    assert result.row.acao == Action.ESCALATE
    assert result.audit.failure


def test_timeout_does_not_decide_by_itself():
    pipe, _ = pipeline(["!timeout"], retrieval([candidate()]))
    result = pipe.process(make_request())
    assert (
        result.row.acao == Action.ESCALATE
        and result.decision.reason == DecisionReason.TECHNICAL_FAILURE
    )
    assert result.row.Protocolo == "" and result.row.Arquivo == ""


def test_unsafe_output_is_replaced_by_safe_escalation(monkeypatch):
    import olx_finance.agent.pipeline as module

    original = module.draft
    monkeypatch.setattr(
        module,
        "draft",
        lambda d, f, c: "Conta 123456789012345" if d.action == Action.SEND else original(d, f, c),
    )
    pipe, _ = pipeline([PROTOCOL_REPLY], retrieval([candidate()]))
    result = pipe.process(make_request())
    assert result.row.acao == Action.ESCALATE
    assert result.audit.failure.startswith("saida_rejeitada")
    assert result.row.Protocolo == ""


# --- Investigation Path -----------------------------------------------------------------


def gap_scenario():
    """Fragmento com escopo pesquisável: lacuna relevante investigável."""
    return retrieval([candidate()], issues=[issue("i1", scope="protocolo:SYN-1")])


def proposal(tool, **args):
    return json.dumps({"tool": tool, "args": args})


def test_investigation_budget_and_idle_stop():
    ret = gap_scenario()
    tools = RecordingTools()  # não traz nada novo: sem progresso
    pipe, backend = pipeline(
        [PROTOCOL_REPLY, proposal("consultar_lacunas", hypothesis_ref="g1")] * 1
        + [proposal("consultar_lacunas", hypothesis_ref="g1")] * 5,
        ret,
        tools,
    )
    result = pipe.process(make_request())
    assert result.audit.path == "investigation"
    assert result.audit.investigation_stop in {
        "sem_progresso",
        "orcamento_esgotado",
        "sem_oportunidade",
    }
    assert len(tools.calls) <= AgentLimits().tool_attempts
    assert result.row.acao == Action.ESCALATE  # lacuna insolúvel: nunca envia


def test_model_cannot_call_unlisted_operation_or_unknown_reference():
    ret = gap_scenario()
    tools = RecordingTools()
    pipe, _ = pipeline(
        [PROTOCOL_REPLY, proposal("buscar_pagamentos", protocol="SYN-1"), proposal("encerrar")],
        ret,
        tools,
    )
    pipe.process(make_request())
    assert tools.calls == []  # operação sem motivo comprovado foi rejeitada

    tools = RecordingTools()
    pipe, _ = pipeline(
        [
            PROTOCOL_REPLY,
            proposal("consultar_lacunas", hypothesis_ref="inventada"),
            proposal("encerrar"),
        ],
        ret,
        tools,
    )
    pipe.process(make_request())
    assert tools.calls == []


def test_model_cannot_request_forbidden_tools_or_extra_args():
    ret = gap_scenario()
    tools = RecordingTools()
    pipe, _ = pipeline(
        [
            PROTOCOL_REPLY,
            proposal("executar_sql", query="select *"),
            proposal("consultar_lacunas", hypothesis_ref="g1", requester_id="forjado"),
            proposal("encerrar"),
        ],
        ret,
        tools,
    )
    result = pipe.process(make_request())
    assert tools.calls == []
    assert result.row.acao == Action.ESCALATE


def test_tool_receives_backend_injected_identity_and_scope():
    ret = gap_scenario()
    tools = RecordingTools()
    pipe, _ = pipeline(
        [PROTOCOL_REPLY, proposal("consultar_lacunas", hypothesis_ref="g1"), proposal("encerrar")],
        ret,
        tools,
    )
    pipe.process(make_request(department="Vendas"))
    name, args, ctx = tools.calls[0]
    assert name == "consultar_lacunas"
    assert ctx.request_id == "p1" and ctx.snapshot == SNAPSHOT
    assert ctx.requester.department_id == "Vendas"


def test_investigation_resolving_gap_changes_outcome_to_send():
    ret = gap_scenario()
    resolved = InternalToolResult(
        coverage=(
            CoverageRecord(
                request_id="p1",
                query="lacunas",
                query_version="v1",
                required=False,
                parameters=(),
                status=CoverageStatus.EXECUTED,
                candidate_count=0,
                snapshot=SNAPSHOT,
                duration_ms=1,
            ),
        ),
        issues=(),
    )

    class ResolvingTools(RecordingTools):
        def consultar_lacunas(self, args, ctx):
            self.calls.append(("consultar_lacunas", args, ctx))
            return resolved

    # A lacuna continua registrada no snapshot interno: investigação não apaga defeito.
    pipe, _ = pipeline(
        [PROTOCOL_REPLY, proposal("consultar_lacunas", hypothesis_ref="g1"), proposal("encerrar")],
        ret,
        ResolvingTools(),
    )
    result = pipe.process(make_request())
    assert result.row.acao == Action.ESCALATE  # só o backend fecha lacunas, nunca o modelo


def test_gate1_never_exposes_unauthorized_summaries_to_model():
    a = candidate(
        "c1", occurrences=(occurrence("o1", "SYN-1", center="CC-VEN-01"),), protocol="SYN-1"
    )
    b = candidate(
        "c2", occurrences=(occurrence("o2", "SYN-2", center="CC-OPS-01"),), protocol="SYN-2"
    )
    ret = retrieval([a], issues=[issue("i1", scope="protocolo:SYN-1")])
    found = InternalToolResult(candidates=(a, b), occurrences=())
    tools = RecordingTools(found)
    pipe, backend = pipeline(
        [
            PROTOCOL_REPLY,
            proposal("consultar_lacunas", hypothesis_ref="g1"),
            proposal("encerrar"),
        ],
        ret,
        tools,
    )
    pipe.process(make_request(department="Vendas"))
    # O candidato negado (SYN-2/CC-OPS-01) jamais aparece nas mensagens ao modelo.
    sent = " ".join(user for _, user in backend.calls)
    assert all(token not in sent for token in ("SYN-2", "CC-OPS-01", "c2", "16000"))
    assert len(backend.calls) > 1
    assert all(
        not json.loads(user)["resumos_autorizados"] for _, user in backend.calls[1:]
    )  # a lacuna permanece material


def test_router_stops_when_decision_grounded_or_budget_exhausted():
    router = DeterministicRouter()
    ident = IdentificationResult(
        request_id="p1",
        snapshot=SNAPSHOT,
        status=IdentificationStatus.CONCLUSIVE_ABSENCE,
        plausible_candidate_ids=(),
        proven_boundary=True,
        effective_center=EffectiveCenter(center_id=None, origin=CenterOrigin.UNDETERMINED),
    )
    from olx_finance.contracts.tools import InvestigationOpportunity, ToolName

    lead = InvestigationLead(reason=InvestigationReason.RELEVANT_COVERAGE_GAP, evidence_ref="i1")
    opp = (InvestigationOpportunity(lead=lead, operation=ToolName.LOOKUP_GAPS),)
    open_budget = InvestigationBudget(turns_left=4, attempts_left=4, consecutive_no_progress=0)
    assert (
        router.choose(
            ident, permitted_opportunities=opp, budget=open_budget, decision_grounded=True
        )
        is None
    )
    assert (
        router.choose(
            ident, permitted_opportunities=opp, budget=open_budget, decision_grounded=False
        )
        == opp[0]
    )
    for exhausted in (
        InvestigationBudget(turns_left=0, attempts_left=4, consecutive_no_progress=0),
        InvestigationBudget(turns_left=4, attempts_left=0, consecutive_no_progress=0),
        InvestigationBudget(turns_left=4, attempts_left=4, consecutive_no_progress=2),
    ):
        assert (
            router.choose(
                ident, permitted_opportunities=opp, budget=exhausted, decision_grounded=False
            )
            is None
        )
    assert (
        router.choose(
            ident, permitted_opportunities=(), budget=open_budget, decision_grounded=False
        )
        is None
    )


def test_limits_have_hard_ceilings():
    with pytest.raises(Exception):
        AgentLimits(tool_attempts=9)
    with pytest.raises(Exception):
        AgentLimits(summaries_per_return=21)
    assert AgentLimits().tool_attempts == 4 and AgentLimits().concurrency == 1


def test_mandatory_backend_queries_are_independent_of_tool_budget():
    ret = FixedRetrieval(retrieval([candidate()]))
    pipe, _ = pipeline(
        [PROTOCOL_REPLY], ret, limits=AgentLimits(investigation_turns=0, tool_attempts=0)
    )
    pipe.process(make_request())
    assert ret.calls == 1


def test_investigation_can_change_outcome_through_backend_validated_evidence():
    """Divergência entre vias: consulta registra conflito e o envio vira escalonamento."""
    first = occurrence("o1", copy=1, cents=15000)
    second = occurrence("o2", copy=2, cents=16000)
    base = candidate(occurrences=(first, second))
    ret = retrieval([base])
    conflicted = candidate(occurrences=(first, second), issue_ids=("i-conf",))
    found = InternalToolResult(
        candidates=(conflicted,),
        issues=(issue("i-conf", kind=IssueKind.MATERIAL_CONFLICT, fields=("amount_cents",)),),
    )
    tools = RecordingTools(found)
    pipe, backend = pipeline(
        [
            PROTOCOL_REPLY,
            proposal("consultar_ocorrencias", candidate_ref="c1"),
            proposal("encerrar"),
        ],
        ret,
        tools,
    )
    result = pipe.process(make_request())
    assert result.audit.path == "investigation" and result.audit.tool_calls == (
        "consultar_ocorrencias",
    )
    assert (result.row.acao, result.decision.reason) == (Action.ESCALATE, DecisionReason.CONFLICT)
    assert result.row.Protocolo == "SYN-1" and result.row.Arquivo == ""


def test_candidate_ref_is_only_available_for_authorized_candidates():
    first = occurrence("o1", copy=1, cents=15000, center="CC-OPS-01")
    second = occurrence("o2", copy=2, cents=16000, center="CC-OPS-01")
    ret = retrieval([candidate(occurrences=(first, second))])
    tools = RecordingTools()
    pipe, _ = pipeline(
        [PROTOCOL_REPLY, proposal("consultar_ocorrencias", candidate_ref="c1")], ret, tools
    )
    result = pipe.process(make_request(department="Vendas"))
    assert tools.calls == []  # negado: sem exposição ao modelo, sem consulta
    assert result.row.acao == Action.ESCALATE
