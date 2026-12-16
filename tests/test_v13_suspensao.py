"""A1/M3 (v1.3): suspensão operacional, retomada segura e sinal de progresso.

Tudo offline, com transporte simulado. Nada aqui demonstra disponibilidade real do provedor.
"""

import csv
import json
import threading
from contextlib import closing

import pytest

from evaluation.evidencias_v11 import Simulated, fixture, sample
from olx_finance.agent.impediment import (
    PROVIDER_FAILURE_THRESHOLD,
    BatchSuspended,
    OperationalImpediment,
)
from olx_finance.agent.openrouter import (
    AUDIT_RESERVE,
    AUTHORIZED_CEILING,
    NANO,
    TOTAL,
    BudgetLedger,
    OpenRouterBackend,
    ProviderFault,
    call_id,
    request_call_ids,
)
from olx_finance.execution import runner as runner_module
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import BatchRunner, ExportError, export_csv, export_partial
from olx_finance.execution.store import ConfigurationMismatch, ExecutionStore

CONFIG = {"skill_sha256": "sintetico", "candidato": "v1.3-teste"}


@pytest.fixture
def make(tmp_path):
    created = []

    def build(**kwargs):
        created.append(Env(tmp_path, **kwargs))
        return created[-1]

    yield build
    for item in created:
        item.close_all()


class Env:
    def __init__(self, tmp_path, *, remote_usage=0, config=CONFIG, call_cost="0"):
        self.tmp, self.config = tmp_path, config
        self.store = fixture(tmp_path, include_novel=True)
        self.batch = list(sample(self.store, include_novel=True))
        self.requests = {req.request_id: req for _, req, _, _ in self.batch}
        self.sim = Simulated({req.text: json.dumps(r) for _, req, r, _ in self.batch})
        self.ledger = BudgetLedger(tmp_path / "gasto.db", key_id="sim", remote_usage=remote_usage)
        self.call_cost = call_cost
        self.behavior = lambda number, payload: None  # None = responde normalmente
        self.sent = []  # (número, texto do último turno)
        self.lock = threading.Lock()
        self.backend = OpenRouterBackend(self._transport, self.ledger)
        self.queues = []

    def _transport(self, path, payload):
        with self.lock:
            number = len(self.sent)
            self.sent.append(payload["messages"][-1]["content"][:200])
        effect = self.behavior(number, payload)
        if effect is not None:
            raise effect
        response = self.sim(path, payload)
        response["usage"]["cost"] = self.call_cost
        return response

    def close_all(self):
        for queue in self.queues:
            queue.close()
        self.queues = []

    def open(self, workers=4, db="execucao.db", config=None):
        self.close_all()
        queue = ExecutionStore(self.tmp / db, config or self.config)
        self.queues.append(queue)
        queue.enqueue(self.requests)
        backend = self.backend
        runner = BatchRunner(
            queue,
            sqlite_pipeline(self.store, backend),
            self.requests.__getitem__,
            workers=workers,
            worker_factory=(lambda: sqlite_pipeline(self.store, backend.independent_session()))
            if workers > 1
            else None,
        )
        return queue, runner

    def registered(self, request_id, attempts=3):
        execution_id = self.queues[-1].execution_id
        ids = set(request_call_ids(request_id, attempts, execution_id=execution_id))
        with self.ledger.transaction() as db:
            return {row[0] for row in db.execute("SELECT id FROM calls")} & ids


def test_avaliacoes_independentes_do_mesmo_pedido_no_livro_historico(make):
    env = make(call_cost="0.000001")
    request_id = min(env.requests)
    env.requests = {request_id: env.requests[request_id]}
    historical = call_id(request_id, "interpretacao", 0)
    env.ledger.reserve(historical, 2_000)
    env.ledger.settle(historical, 1_500)
    env.ledger.raise_ceiling(
        AUTHORIZED_CEILING,
        evidence="teto sintético conferido",
        remote_limit=10 * NANO,
        remote_usage=0,
    )
    before = BudgetLedger.inspect(env.ledger.path)

    execution_ids = set()
    charged_ids = set()
    for workers, path in ((1, "primeira.db"), (2, "segunda.db")):
        queue, runner = env.open(workers=workers, db=path)
        assert runner.run() == {"concluido": 1}
        assert queue.status()["completo"] and not queue.open_holds()
        assert queue.execution_id
        execution_ids.add(queue.execution_id)
        expected = call_id(request_id, "interpretacao", 0, execution_id=queue.execution_id)
        assert env.registered(request_id) == {expected}
        charged_ids.add(expected)

    assert len(execution_ids) == len(charged_ids) == len(env.sent) == 2
    after = BudgetLedger.inspect(env.ledger.path)
    assert after["chamadas_registradas"] == 3 and after["chamadas_com_reserva_aberta"] == 0
    assert after["custo_liquidado_nano_usd"] == 3_500
    assert after["teto_nano_usd"] == before["teto_nano_usd"] == AUTHORIZED_CEILING
    assert after["historico_do_teto"] == before["historico_do_teto"]
    with env.ledger.transaction() as db:
        assert db.execute(
            "SELECT reserved,charged FROM calls WHERE id=?", (historical,)
        ).fetchone() == (
            2_000,
            1_500,
        )


def test_retomada_da_mesma_execucao_preserva_identidade_e_cobranca(make):
    env = make(call_cost="0.000001")
    request_id, remaining = sorted(env.requests)[:2]
    env.requests = {key: env.requests[key] for key in (request_id, remaining)}
    queue, runner = env.open(workers=1)
    assert runner.run(limit=1) == {"concluido": 1, "pendente": 1}
    execution_id = queue.execution_id
    calls = env.registered(request_id)
    before = BudgetLedger.inspect(env.ledger.path)
    assert len(calls) == len(env.sent) == 1 and before["custo_liquidado_nano_usd"] == 1_000

    queue, runner = env.open(workers=1)
    assert queue.execution_id == execution_id and execution_id is not None
    assert runner.run() == {"concluido": 2}
    assert queue.attempts(request_id) == 1
    assert env.registered(request_id) == calls
    assert len(env.registered(remaining)) == len(env.sent) - 1 > 0
    after = BudgetLedger.inspect(env.ledger.path)
    assert after["custo_liquidado_nano_usd"] == 1_000 * len(env.sent)
    assert runner.run() == {"concluido": 2}
    assert BudgetLedger.inspect(env.ledger.path) == after


def test_orcamento_esgotado_antes_da_inferencia_suspende_sem_csv_tecnico(tmp_path, make):
    env = make(remote_usage=TOTAL - AUDIT_RESERVE)
    queue, runner = env.open(workers=4)
    with pytest.raises(BatchSuspended) as caught:
        runner.run()
        pytest.fail("deveria suspender")
    assert caught.value.cause == "orcamento_esgotado"
    assert env.sent == []  # nenhuma chamada saiu
    status = queue.status()
    assert queue.results() == [] and not status["completo"]
    assert "falha" not in status["contagens"] and "concluido" not in status["contagens"]
    assert status["suspensao"]["causa"] == "orcamento_esgotado"
    assert env.ledger.summary()["reservas_em_aberto_nano_usd"] == 0
    with pytest.raises(ExportError, match="suspenso"):
        export_csv(queue, set(env.requests), tmp_path / "final.csv")


def test_falha_de_autenticacao_suspende_e_bloqueia_novas_inferencias(tmp_path, make):
    env = make()
    env.behavior = lambda number, payload: ProviderFault("OpenRouter HTTP 401", "auth")
    queue, runner = env.open(workers=1)
    with pytest.raises(BatchSuspended) as caught:
        runner.run()
    assert caught.value.cause == "autenticacao_ou_credito"
    assert len(env.sent) == 1  # a primeira falha encerra o despacho
    assert queue.results() == []
    # sem repetir: com o lote suspenso, nada é despachado nem enviado
    with pytest.raises(BatchSuspended):
        runner.run()
    assert len(env.sent) == 1


def test_indisponibilidade_sistemica_em_lote_concorrente(tmp_path, make):
    env = make()
    env.behavior = lambda number, payload: ProviderFault("OpenRouter HTTP 503", "indisponivel")
    queue, runner = env.open(workers=4)
    with pytest.raises(BatchSuspended) as caught:
        runner.run()
    assert caught.value.cause == "indisponibilidade_do_provedor"
    # limiar determinístico: nunca mais que o limiar de falhas consecutivas e os pedidos em voo
    assert PROVIDER_FAILURE_THRESHOLD <= len(env.sent) <= PROVIDER_FAILURE_THRESHOLD + 3
    assert queue.results() == [] and "falha" not in queue.counts()
    assert queue.status()["suspensao"]["detalhe"].endswith("falhas_consecutivas")


def test_falha_isolada_do_provedor_nao_e_indisponibilidade_sistemica(tmp_path, make):
    env = make()
    env.behavior = lambda number, payload: (
        ProviderFault("OpenRouter HTTP 503", "indisponivel") if number == 2 else None
    )
    queue, runner = env.open(workers=1)
    with closing(queue):
        runner.run()
        assert queue.status()["completo"] and queue.suspension() is None
        assert export_csv(queue, set(env.requests), tmp_path / "final.csv") == len(env.requests)


def test_timeout_com_cobranca_incerta_retem_sem_reenvio_nem_liberacao(tmp_path, make):
    env = make()
    target = sorted(env.requests)[0]
    text = env.requests[target].text
    env.behavior = lambda number, payload: (
        ProviderFault("TimeoutError", "incerto")
        if payload["messages"][-1]["content"] == text and len(payload["messages"]) == 2
        else None
    )
    queue, runner = env.open(workers=1)
    with closing(queue):
        runner.run()
        holds = queue.open_holds()
        assert [(h["pedido"], h["tipo"]) for h in holds] == [(target, "conciliacao")]
        assert target not in {r.request_id for r in queue.results()}  # nunca vira escalonamento
        assert len(queue.results()) == len(env.requests) - 1
        reserved = env.ledger.summary()["reservas_em_aberto_nano_usd"]
        assert reserved > 0  # reserva incerta preservada
        sent = len(env.sent)
        assert len(env.registered(target)) == 1
        with pytest.raises(ExportError, match="retidos"):
            export_csv(queue, set(env.requests), tmp_path / "final.csv")
    # retomada: o pedido retido não é reenviado e a reserva continua aberta
    env.behavior = lambda number, payload: None
    queue, runner = env.open(workers=1)
    with closing(queue):
        runner.run()
        assert len(env.sent) == sent and len(env.registered(target)) == 1
        assert env.ledger.summary()["reservas_em_aberto_nano_usd"] == reserved
        assert [h["pedido"] for h in queue.open_holds()] == [target]
        # decisão explícita do operador: reprocessa com identificador novo, sem tocar a reserva
        queue.resolve_hold(target, "conciliado na conta do provedor; sem cobrança")
        runner.run()
        assert len(env.registered(target)) == 2
        assert env.ledger.summary()["reservas_em_aberto_nano_usd"] == reserved
        assert queue.status()["completo"]
        assert export_csv(queue, set(env.requests), tmp_path / "final.csv") == len(env.requests)


def test_suspensao_preserva_concluidos_pendentes_e_exportacao_parcial_e_marcada(tmp_path, make):
    env = make()
    env.behavior = lambda number, payload: (
        ProviderFault("OpenRouter HTTP 401", "auth") if number >= 8 else None
    )
    queue, runner = env.open(workers=4)
    with pytest.raises(BatchSuspended):
        runner.run()
    done = {r.request_id: r for r in queue.results()}
    assert done and len(done) < len(env.requests)
    counts = queue.counts()
    assert counts["concluido"] + counts.get("falha", 0) == len(done)
    assert counts["concluido"] + counts["pendente"] == len(env.requests)  # nada perdido nem preso
    with pytest.raises(ExportError):
        runner_module.export_partial(queue, tmp_path / "final.csv")  # nome de lote final recusado
    manifest = export_partial(queue, tmp_path / "lote.PARCIAL.csv")
    assert manifest["estado"] == "INCOMPLETO_NAO_E_LOTE_FINAL"
    assert manifest["suspensao"]["causa"] == "autenticacao_ou_credito"
    with (tmp_path / "lote.PARCIAL.csv").open(newline="") as handle:
        assert len(list(csv.reader(handle))) == len(done) + 1
    assert (tmp_path / "lote.PARCIAL.csv.manifesto.json").exists()
    # retomada após resolução comprovada: sem duplicar nem reenviar o que já foi concluído
    before = {r.request_id: r for r in queue.results()}
    sent_before = len(env.sent)
    with pytest.raises(BatchSuspended):
        runner.run()
    assert len(env.sent) == sent_before
    with pytest.raises(ValueError, match="evidência"):
        queue.lift_suspension("  ")
    env.behavior = lambda number, payload: None
    queue.lift_suspension("credencial rotacionada e conferida pelo operador")
    assert queue.suspension() is None and queue.db.execute(
        "SELECT count(*) FROM run_meta WHERE key='suspensoes_anteriores'"
    ).fetchone() == (1,)
    runner.guard.halt = None  # novo processo: sessão sem bandeira herdada
    runner.run()
    # pedidos cuja chamada foi rejeitada com reserva em aberto exigem conciliação (sem reenvio)
    held = queue.open_holds()
    assert held and {h["causa"] for h in held} == {"reserva_em_aberto"}
    assert not queue.status()["completo"]
    with pytest.raises(ExportError, match="retidos"):
        export_csv(queue, set(env.requests), tmp_path / "final.csv")
    for hold in held:
        queue.resolve_hold(hold["pedido"], "HTTP 401 antes da geração: sem cobrança conferida")
    runner.run()
    after = {r.request_id: r for r in queue.results()}
    assert set(after) == set(env.requests) and len(queue.results()) == len(env.requests)
    assert all(after[key] == value for key, value in before.items())  # decisões preservadas
    assert export_csv(queue, set(env.requests), tmp_path / "final.csv") == len(env.requests)


@pytest.mark.parametrize("legacy", [False, True])
def test_triagem_na_retomada_retem_pedido_com_reserva_aberta_de_processo_morto(make, legacy):
    env = make()
    queue, _ = env.open(workers=1)
    if legacy:
        # Reproduz o esquema histórico, antes de existir identidade da execução.
        queue.db.execute("DELETE FROM run_meta WHERE key='execution_id'")
        queue, _ = env.open(workers=1)
    execution_id = queue.execution_id
    assert (execution_id is None) == legacy
    victim = queue.claim()
    pending = call_id(victim, "investigacao", 0, execution_id=execution_id)
    env.ledger.reserve(pending, 1_000)  # chamada em voo sem liquidação
    queue.close()
    queue, runner = env.open(workers=1)  # reabrir devolve 'processando' à fila
    with closing(queue):
        assert queue.execution_id == execution_id
        runner.run()
        assert [h["pedido"] for h in queue.open_holds()] == [victim]
        assert victim not in {r.request_id for r in queue.results()}
        assert env.registered(victim) == {pending}
        assert env.ledger.summary()["reservas_em_aberto_nano_usd"] == 1_000


def test_interrupcao_concorrente_preserva_concluidos_e_nao_gera_escalonamento(
    tmp_path, make, monkeypatch
):
    env = make()
    queue, runner = env.open(workers=4)
    real_wait, rounds = runner_module.wait, []

    def interrupting(pending, **kwargs):
        rounds.append(len(pending))
        if len(rounds) == 3:
            raise KeyboardInterrupt
        return real_wait(pending, **kwargs)

    monkeypatch.setattr(runner_module, "wait", interrupting)
    with pytest.raises(KeyboardInterrupt):
        runner.run()
    monkeypatch.undo()
    counts = queue.counts()
    assert "falha" not in counts and queue.suspension() is None
    assert counts.get("processando", 0) == 0  # em voo concluídos ou devolvidos à fila
    assert counts.get("concluido", 0) + counts.get("pendente", 0) == len(env.requests)
    done = {r.request_id for r in queue.results()}
    runner.guard.halt = None  # novo processo
    for hold in queue.open_holds():
        queue.resolve_hold(hold["pedido"], "sem chamada em voo")
    runner.run()
    assert {r.request_id for r in queue.results()} == set(env.requests)
    assert done <= {r.request_id for r in queue.results()}


def test_retomada_recusa_configuracao_ou_candidato_incompativel(tmp_path, make):
    env = make()
    queue, runner = env.open(workers=1)
    runner.run(limit=2)
    queue.close()
    with pytest.raises(ConfigurationMismatch):
        env.open(config=CONFIG | {"candidato": "v1.3-outro"})
    with pytest.raises(ConfigurationMismatch):
        env.open(config=CONFIG | {"skill_sha256": "diferente"})


def test_impedimento_nao_e_absorvido_por_tratadores_de_falha_segura():
    assert not issubclass(OperationalImpediment, Exception)


def test_m3_mudou_estado_verificado_reflete_o_progresso_efetivo(tmp_path, make, monkeypatch):
    """Compara o sinal enviado ao modelo com a assinatura verificada, medida de forma independente."""
    from olx_finance.agent.investigation import Investigator

    env = make()
    observed = []
    original = Investigator._native_execute

    def spy(self, request, clues, state, call, report):
        before = self._signature(state.identification)
        response = original(self, request, clues, state, call, report)
        after = self._signature(state.identification)
        if "verificacao" in response:
            observed.append(
                (call.name, response["verificacao"]["mudou_estado_verificado"], before != after)
            )
        return response

    monkeypatch.setattr(Investigator, "_native_execute", spy)
    queue, runner = env.open(workers=1)
    runner.run()
    assert observed and all(flag is real for _, flag, real in observed), observed
    assert {real for *_, real in observed} == {True, False}  # consulta sem e com progresso real
    assert any(name == "buscar_evidencias" and not flag for name, flag, _ in observed)


def test_banco_v12_historico_e_recusado_pelo_novo_candidato(tmp_path):
    """O banco sintético da v1.2 (cópia) não pode ser retomado com a identidade v1.3."""
    import shutil
    import sqlite3
    from pathlib import Path

    from olx_finance.agent.native import load_skill
    from olx_finance.execution.candidate import candidate_identity

    original = Path.home() / ".local/state/olx-evidencias-v11/execucao-sintetica-v12.db"
    if not original.exists():
        pytest.skip("banco histórico indisponível neste ambiente")
    copy = tmp_path / "v12.db"
    shutil.copy(original, copy)
    with closing(sqlite3.connect(f"file:{copy}?mode=ro&immutable=1", uri=True)) as db:
        stored = json.loads(
            db.execute("SELECT value FROM run_meta WHERE key='config_json'").fetchone()[0]
        )
    novo = stored | {
        "identidade_candidato": candidate_identity(
            skill_sha256=load_skill()[1], snapshot=stored["snapshot"]
        )
    }
    with pytest.raises(ConfigurationMismatch):
        ExecutionStore(copy, novo)


def test_identidade_do_candidato_muda_com_limites_skill_e_snapshot():
    from olx_finance.execution.candidate import candidate_identity

    base = candidate_identity(skill_sha256="a", snapshot="s")
    assert base == candidate_identity(skill_sha256="a", snapshot="s")
    assert base != candidate_identity(skill_sha256="b", snapshot="s")
    assert base != candidate_identity(skill_sha256="a", snapshot="t")
    assert base["codigo_sha256"] and base["limites"]["concurrency"] == 1


def test_interrupcao_sequencial_registra_suspensao_e_retoma_sem_reenvio_cego(tmp_path, make):
    env = make()
    queue, runner = env.open(workers=1)
    runner.run(limit=3)

    def interrompe(number, payload):
        return KeyboardInterrupt()

    env.behavior = interrompe
    with pytest.raises(KeyboardInterrupt):
        runner.run(limit=2)
    assert queue.suspension() is None  # a interrupção do operador não exige evidência
    assert queue.counts()["concluido"] == 3 and "falha" not in queue.counts()
    env.behavior = lambda number, payload: None
    queue, runner = env.open(workers=1)
    runner.run()
    # o pedido em voo deixou reserva aberta: exige conciliação, não reenvio automático
    assert [h["causa"] for h in queue.open_holds()] == ["reserva_em_aberto"]
    for hold in queue.open_holds():
        queue.resolve_hold(hold["pedido"], "sem chamada concluída conferida")
    runner.run()
    assert queue.status()["completo"]


# --- teto financeiro acumulado (US$ 5 -> US$ 7) ------------------------------------------------


def _ledger(tmp_path, usage=0):
    from olx_finance.agent.openrouter import BudgetLedger

    return BudgetLedger(tmp_path / "livro.db", key_id="k", remote_usage=usage)


def test_elevar_teto_preserva_gasto_reservas_e_historico(tmp_path):
    from olx_finance.agent.openrouter import AUTHORIZED_CEILING, NANO, BudgetError

    ledger = _ledger(tmp_path, usage=NANO // 100)
    ledger.reserve("liquidada", 1_000)
    ledger.settle("liquidada", 700)
    ledger.reserve("incerta", 2_000)
    with ledger.transaction() as db:
        before = db.execute("SELECT * FROM calls ORDER BY id").fetchall()
    with pytest.raises(BudgetError, match="saldo seguro"):
        ledger.reserve("grande", 4 * NANO + NANO // 2)  # 0,01 + reservas + 4,5 > 4,5
    summary = ledger.raise_ceiling(
        AUTHORIZED_CEILING,
        evidence="conta conferida",
        remote_limit=10 * NANO,
        remote_usage=NANO // 100,
    )
    assert summary["teto_nano_usd"] == 7 * NANO
    assert summary["reservas_em_aberto_nano_usd"] == 2_000  # incerta intocada
    with ledger.transaction() as db:
        assert db.execute("SELECT * FROM calls ORDER BY id").fetchall() == before
    ledger.reserve("grande", 4 * NANO + NANO // 2)  # agora cabe sob US$ 6,5 seguros
    seen = BudgetLedger_inspect(tmp_path / "livro.db")
    assert seen["historico_do_teto"][0][:2] == (7 * NANO, "conta conferida")
    assert seen["chamadas_com_reserva_aberta"] == 2 and not seen["bloqueado"]


def BudgetLedger_inspect(path):  # noqa: N802 - atalho de leitura
    from olx_finance.agent.openrouter import BudgetLedger

    return BudgetLedger.inspect(path)


@pytest.mark.parametrize(
    ("new", "evidence", "limit", "usage", "message"),
    [
        (5_000_000_000, "x", 10_000_000_000, 0, "superar o atual"),  # não diminui nem repete
        (7_000_000_001, "x", 10_000_000_000, 0, "autorização"),  # acima do autorizado
        (7_000_000_000, " ", 10_000_000_000, 0, "evidência"),
        (7_000_000_000, "x", 5_000_000_000, 0, "autorização e na chave"),  # chave sem folga
        (7_000_000_000, "x", 6_000_000_000, 0, "perfil dedicado"),
        (7_000_000_000, "x", 10_000_000_000, 6_800_000_000, "superam o novo teto"),
    ],
)
def test_elevacao_do_teto_recusa_pedidos_inseguros(tmp_path, new, evidence, limit, usage, message):
    from olx_finance.agent.openrouter import BudgetError

    ledger = _ledger(tmp_path)
    with pytest.raises(BudgetError, match=message):
        ledger.raise_ceiling(new, evidence=evidence, remote_limit=limit, remote_usage=usage)
    assert ledger.summary()["teto_nano_usd"] == 5_000_000_000


def test_livro_bloqueado_por_incoerencia_nao_aceita_novo_teto(tmp_path):
    from olx_finance.agent.openrouter import NANO, BudgetError

    ledger = _ledger(tmp_path)
    ledger.reserve("a", 1_000)
    with pytest.raises(BudgetError, match="bloqueado"):
        ledger.settle("a", 5_000)  # cobrança acima da reserva
    with pytest.raises(BudgetError, match="bloqueado"):
        ledger.raise_ceiling(7 * NANO, evidence="x", remote_limit=10 * NANO, remote_usage=0)


def test_chave_de_dez_dolares_e_aceita_e_outro_limite_nao(monkeypatch):
    from olx_finance.agent.openrouter import NANO, BudgetError, FinancialHTTP

    http = FinancialHTTP("sk-or-v1-" + "a" * 30)

    def account(limit, remaining, usage):
        return {
            "data": {
                "limit": limit,
                "limit_remaining": remaining,
                "usage": usage,
                "limit_reset": None,
                "is_free_tier": False,
                "byok_usage": 0,
            }
        }

    monkeypatch.setattr(FinancialHTTP, "__call__", lambda self, path, data: account(10, 9.99, 0.01))
    receipt = http.account_usage()
    assert receipt["limite_nano_usd"] == 10 * NANO and receipt["uso_remoto_nano_usd"] == NANO // 100
    monkeypatch.setattr(FinancialHTTP, "__call__", lambda self, path, data: account(6, 6, 0))
    with pytest.raises(BudgetError, match="perfil dedicado"):
        http.account_usage()


def test_lote_suspenso_por_orcamento_retoma_apos_elevar_o_teto(tmp_path, make):
    from olx_finance.agent.openrouter import NANO

    env = make(remote_usage=TOTAL - AUDIT_RESERVE)
    queue, runner = env.open(workers=4)
    with pytest.raises(BatchSuspended):
        runner.run()
    assert queue.results() == []
    env.ledger.raise_ceiling(
        7 * NANO,
        evidence="teto autorizado",
        remote_limit=10 * NANO,
        remote_usage=TOTAL - AUDIT_RESERVE,
    )
    queue.lift_suspension("teto elevado para US$ 7 e conferido")
    runner.guard.halt = None
    runner.run()
    assert queue.status()["completo"] and len(queue.results()) == len(env.requests)


def test_execucao_privada_gera_csv_completo_ou_parcial_marcado(tmp_path, make):
    from evaluation.lote_privado import execute_batch, validate_csv

    env = make()
    kwargs = {"store": env.store, "requests": env.requests, "ids": set(env.requests)}
    done = execute_batch(
        backend=env.backend,
        execution=tmp_path / "a.db",
        out=tmp_path / "ok",
        phase="oficial",
        **kwargs,
    )
    assert done["estado"] == "completo" and done["contabilidade"]["teto_nano_usd"] == TOTAL
    csv_path = tmp_path / "ok/predicoes-oficial.csv"
    assert validate_csv(csv_path, set(env.requests))["valido"]
    with pytest.raises(ExportError):
        validate_csv(csv_path, set(env.requests) | {"ausente"})


def test_perfil_contingencial_com_quatro_workers_preserva_controles(tmp_path, make):
    import sqlite3

    from evaluation.lote_privado import execute_batch

    env = make(call_cost="0.001")
    kwargs = dict(
        store=env.store,
        backend=env.backend,
        requests=env.requests,
        ids=set(env.requests),
        execution=tmp_path / "contingencia.db",
        out=tmp_path / "contingencia",
        phase="avaliar-200",
    )
    done = execute_batch(**kwargs, investigation_enabled=False)
    assert done["estado"] == "completo" and done["investigacao_complementar"] is False
    assert done["desempenho"]["vias"] == {"fast": len(env.requests)}
    eligible = len(env.requests) - sum(label == "invalido" for label, *_ in env.batch)
    assert len(env.sent) == eligible
    with closing(sqlite3.connect(kwargs["execution"])) as db:
        config = json.loads(
            db.execute("SELECT value FROM run_meta WHERE key='config_json'").fetchone()[0]
        )
        assert config["concorrencia"] == 4 and config["investigacao_complementar"] is False
        assert (
            db.execute("SELECT count(*) FROM checkpoints WHERE stage='interpretacao'").fetchone()[0]
            == eligible
        )
        for (raw,) in db.execute("SELECT audit FROM results"):
            audit = json.loads(raw)
            assert audit["investigation_enabled"] is False and not audit["tool_calls"]
            if audit["identification"] == "identidade_invalida_sem_inferencia":
                assert audit["interpretation_attempts"] == 0 and not audit["inference_usage"]
                continue
            assert audit["interpretation_attempts"] == 1 and len(audit["inference_usage"]) == 1
            assert any(
                query["query"] == "documental" and query["required"] for query in audit["coverage"]
            )
            if audit["action"] == "enviar":
                assert audit["evidence"]["proven_boundary"]
                assert {
                    item["status"] for item in audit["evidence"]["authorizations"].values()
                } == {"permitida"}
    assert done["contabilidade"]["custo_liquidado_nano_usd"] == eligible * NANO // 1000
    assert done["contabilidade"]["reservas_em_aberto_nano_usd"] == 0
    with pytest.raises(ConfigurationMismatch):
        execute_batch(**kwargs)
    resumed = execute_batch(**kwargs, investigation_enabled=False)
    assert resumed["configuracao_execucao"] == done["configuracao_execucao"]
    assert len(env.sent) == eligible


def test_execucao_privada_suspensa_gera_somente_parcial_marcado(tmp_path, make):
    from evaluation.lote_privado import execute_batch
    from olx_finance.agent.openrouter import ProviderFault as Fault

    second = make()
    second.behavior = lambda n, p: Fault("OpenRouter HTTP 401", "auth") if n >= 6 else None
    partial = execute_batch(
        store=second.store,
        backend=second.backend,
        requests=second.requests,
        ids=set(second.requests),
        execution=tmp_path / "b.db",
        out=tmp_path / "parcial",
        phase="oficial",
    )
    assert partial["estado"] == "INCOMPLETO" and partial["suspensao"]["causa"].startswith("auten")
    assert (tmp_path / "parcial/predicoes-oficial.PARCIAL.csv").exists()
    assert not (tmp_path / "parcial/predicoes-oficial.csv").exists()


def test_interrupcao_do_operador_exporta_somente_parcial_marcado(tmp_path, make, monkeypatch):
    from evaluation import lote_privado
    from olx_finance.execution.runner import BatchRunner

    env = make()
    original = BatchRunner.run

    def run_then_interrupt(self, limit=None):
        original(self, limit=3)
        raise KeyboardInterrupt

    monkeypatch.setattr(BatchRunner, "run", run_then_interrupt)
    partial = lote_privado.execute_batch(
        store=env.store,
        backend=env.backend,
        requests=env.requests,
        ids=set(env.requests),
        execution=tmp_path / "c.db",
        out=tmp_path / "parcial",
        phase="oficial",
        investigation_enabled=False,
    )
    assert partial["estado"] == "INCOMPLETO"
    assert partial["suspensao"]["causa"] == "interrompido"
    assert (tmp_path / "parcial/predicoes-oficial.PARCIAL.csv").exists()
    assert not (tmp_path / "parcial/predicoes-oficial.csv").exists()
    assert partial["contabilidade"]["reservas_em_aberto_nano_usd"] == 0
    monkeypatch.setattr(BatchRunner, "run", original)
    sent = len(env.sent)
    resumed = lote_privado.execute_batch(
        store=env.store,
        backend=env.backend,
        requests=env.requests,
        ids=set(env.requests),
        execution=tmp_path / "c.db",
        out=tmp_path / "parcial",
        phase="oficial",
        investigation_enabled=False,
    )
    eligible = len(env.requests) - sum(label == "invalido" for label, *_ in env.batch)
    assert resumed["estado"] == "completo" and sent <= len(env.sent) == eligible
    assert (tmp_path / "parcial/predicoes-oficial.csv").exists()


def test_exportacao_offline_dos_checkpoints_sem_provedor(tmp_path, make, monkeypatch):
    import csv as _csv

    from evaluation import lote_privado
    from olx_finance.execution.runner import BatchRunner

    env = make()
    original = BatchRunner.run

    def run_then_interrupt(self, limit=None):
        original(self, limit=3)
        raise KeyboardInterrupt

    monkeypatch.setattr(BatchRunner, "run", run_then_interrupt)
    common = dict(store=env.store, requests=env.requests, ids=set(env.requests))
    lote_privado.execute_batch(
        backend=env.backend,
        execution=tmp_path / "d.db",
        out=tmp_path / "a",
        phase="oficial",
        investigation_enabled=False,
        **common,
    )
    sent = len(env.sent)
    manifest = lote_privado.export_checkpoints(
        execution=tmp_path / "d.db",
        out=tmp_path / "b",
        phase="oficial",
        investigation_enabled=False,
        **common,
    )
    assert len(env.sent) == sent and manifest["estado"] == "INCOMPLETO_NAO_E_LOTE_FINAL"
    with (tmp_path / "b/predicoes-oficial.PARCIAL.csv").open(encoding="utf-8") as handle:
        rows = list(_csv.reader(handle))
    ids = [row[0] for row in rows[1:]]
    assert len(rows[0]) == 6 and len(ids) == len(set(ids)) == manifest["linhas_concluidas"] > 0
    assert set(ids) < set(env.requests)
    with pytest.raises(ConfigurationMismatch):
        lote_privado.export_checkpoints(
            execution=tmp_path / "d.db",
            out=tmp_path / "c",
            phase="oficial",
            investigation_enabled=True,
            **common,
        )
