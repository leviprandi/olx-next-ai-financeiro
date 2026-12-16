"""Processamento persistente com checkpoint de interpretação, retomada e exportação do CSV."""

import csv
import io
import json
import logging
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock

from olx_finance.agent.impediment import (
    MAX_REQUEST_ATTEMPTS,
    BatchSuspended,
    Cause,
    OperationalImpediment,
    ProviderGuard,
)
from olx_finance.agent.openrouter import OpenRouterBackend, request_call_ids
from olx_finance.agent.pipeline import AgentPipeline, Processed
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import CSV_HEADER, PredictionRow
from olx_finance.contracts.request import Request
from olx_finance.output.templates import draft, to_row, validate_draft_shape
from olx_finance.policy.clues import Clues
from olx_finance.policy.decision import technical_failure
from olx_finance.policy.mode import resolve_mode

from .store import ConfigurationMismatch, ExecutionStore, StoredResult

log = logging.getLogger(__name__)


class ExportError(ValueError):
    """CSV não pode ser gerado com segurança (linhas faltantes, extras ou duplicadas)."""


class BatchRunner:
    def __init__(
        self,
        store: ExecutionStore,
        pipeline: AgentPipeline,
        load_request: Callable[[str], Request],
        *,
        worker_factory: Callable[[], AgentPipeline] | None = None,
        workers: int = 1,
    ) -> None:
        if resolve_mode(pipeline.mode) != resolve_mode(store.mode):
            raise ConfigurationMismatch("modo_do_runner_divergente")
        if not 1 <= workers <= 4 or (workers > 1 and worker_factory is None):
            raise ValueError("concorrência exige fábrica de sessões (1 a 4)")
        self.store, self.pipeline, self.load_request = store, pipeline, load_request
        self.worker_factory, self.workers = worker_factory, workers
        self.peak_workers = 0
        backend = getattr(pipeline, "backend", None)
        self.native = isinstance(backend, OpenRouterBackend)
        self.guard = backend.guard if self.native else ProviderGuard()
        if self.native:
            backend.supervised = True

    def run(self, limit: int | None = None) -> dict[str, int]:
        """Processa a fila com escrita exclusiva do coordenador."""
        if resolve_mode(self.pipeline.mode) != resolve_mode(self.store.mode):
            raise ConfigurationMismatch("modo_do_runner_divergente")
        self._refuse_if_suspended()
        self._screen_resumed()
        if self.workers > 1:
            counts = self._concurrent(limit)
        else:
            done = 0
            try:
                while limit is None or done < limit:
                    request_id = self.store.claim()
                    if request_id is None:
                        break
                    if not self._process_one(request_id):
                        break
                    done += 1
            except KeyboardInterrupt:
                # o pedido em voo permanece 'processando'; a triagem da retomada o confere no livro
                raise
            counts = self.store.counts()
        self._refuse_if_suspended()
        return counts

    def _refuse_if_suspended(self) -> None:
        state = self.store.suspension()
        if state is not None:
            raise BatchSuspended(state["causa"], state["detalhe"])

    def _screen_resumed(self) -> None:
        """Retomada: pedido com reserva aberta no livro exige conciliação, nunca reenvio."""
        if not self.native:
            return
        ledger = self.pipeline.backend.ledger
        for request_id, attempts, cleared in self.store.screening_candidates():
            ids = request_call_ids(
                request_id, attempts, first_epoch=cleared, execution_id=self.store.execution_id
            )
            if cleared < attempts and ledger.open_reservations(ids):
                self.store.hold(
                    request_id, "conciliacao", "reserva_em_aberto", "retomada_apos_interrupcao"
                )

    def _epoch(self, request_id: str) -> int:
        """Época de chamada = tentativas anteriores: reenvio seguro nunca reutiliza identificador."""
        return max(self.store.attempts(request_id) - 1, 0)

    def _arm(self, pipeline: AgentPipeline, epoch: int) -> None:
        if isinstance(pipeline.backend, OpenRouterBackend):
            pipeline.backend.epoch = epoch
            pipeline.backend.execution_id = self.store.execution_id

    def _impeded(self, request_id: str, impediment: OperationalImpediment) -> None:
        """Preserva o pedido sem gerar linha de decisão e registra a suspensão, se sistêmica."""
        if impediment.systemic:
            self.guard.trip(impediment)
            if impediment.cause != Cause.INTERRUPTED:  # interrupção do operador não exige evidência
                self.store.suspend(impediment.cause.value, impediment.detail)
        if impediment.uncertain:
            self.store.hold(request_id, "conciliacao", impediment.cause.value, impediment.detail)
        elif not impediment.systemic and self.store.attempts(request_id) >= MAX_REQUEST_ATTEMPTS:
            self.store.hold(request_id, "deliberacao", "tentativas_esgotadas", impediment.detail)
        else:
            self.store.release(request_id)

    def _concurrent(self, limit):
        events = SimpleQueue()
        interrupt = Event()
        active_lock = Lock()
        active = 0

        def work(request_id, saved, epoch):
            nonlocal active
            with active_lock:
                active += 1
                self.peak_workers = max(self.peak_workers, active)
            try:
                session = self.worker_factory()
                self._arm(session, epoch)
                if isinstance(session.backend, OpenRouterBackend):
                    session.backend.cancelled = interrupt.is_set
                request = self.load_request(request_id)
                if request.request_id != request_id:
                    raise ValueError("pedido carregado diverge do identificador")
                interpretation = InterpretedRequest.model_validate_json(saved) if saved else None
                return session.process(
                    request,
                    interpretation=interpretation,
                    on_interpreted=lambda data: events.put((request_id, data.model_dump_json())),
                )
            finally:
                with active_lock:
                    active -= 1

        def save_checkpoints():
            while True:
                try:
                    request_id, serialized = events.get_nowait()
                except Empty:
                    return
                self.store.checkpoint(request_id, "interpretacao", serialized)

        submitted = 0
        pending = {}
        exhausted = False
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            try:
                while not exhausted or pending:
                    while not exhausted and len(pending) < self.workers:
                        request_id = (
                            self.store.claim()
                            if (limit is None or submitted < limit) and not self.guard.tripped()
                            else None
                        )
                        if request_id is None:
                            exhausted = True
                            break
                        saved = self.store.get_checkpoint(request_id, "interpretacao")
                        pending[
                            executor.submit(work, request_id, saved, self._epoch(request_id))
                        ] = request_id
                        submitted += 1
                    if not pending:
                        break
                    completed, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                    save_checkpoints()
                    for task in completed:
                        self._finish(pending.pop(task), task)
            except KeyboardInterrupt:
                interrupt.set()
                self.guard.trip(OperationalImpediment(Cause.INTERRUPTED, "ctrl_c"))
                wait(pending)
                save_checkpoints()
                for task, request_id in list(pending.items()):
                    self._finish(request_id, task)
                raise
            finally:
                save_checkpoints()
        return self.store.counts()

    def _finish(self, request_id: str, task) -> None:
        try:
            processed = task.result()
        except OperationalImpediment as impediment:
            self._impeded(request_id, impediment)
        except Exception as exc:  # worker falhou antes de produzir resultado
            log.warning("falha do worker: %s", type(exc).__name__)
            decision = technical_failure(request_id)
            row = to_row(decision, draft(decision, None, Clues()))
            self.store.complete(
                _stored(row), {"failure": type(exc).__name__}, failed=type(exc).__name__
            )
        else:
            self.store.complete(
                _stored(processed.row), _audit(processed), failed=processed.audit.failure
            )

    def _process_one(self, request_id: str) -> bool:
        """Devolve False quando o impedimento sistêmico interrompe o despacho."""
        try:
            self._arm(self.pipeline, self._epoch(request_id))
            request = self.load_request(request_id)
            if request.request_id != request_id:
                raise ValueError("pedido carregado diverge do identificador")
            interpretation = None
            saved = self.store.get_checkpoint(request_id, "interpretacao")
            if saved is not None:
                interpretation = InterpretedRequest.model_validate_json(saved)
            processed = self.pipeline.process(
                request,
                interpretation=interpretation,
                on_interpreted=lambda item: self.store.checkpoint(
                    request_id, "interpretacao", item.model_dump_json()
                ),
            )
        except OperationalImpediment as impediment:
            self._impeded(request_id, impediment)
            return not impediment.systemic
        except Exception as error:  # noqa: BLE001 - registra tipo, não conteúdo, e conclui seguro
            log.warning("falha ao processar pedido: %s", type(error).__name__)
            decision = technical_failure(request_id)
            row = to_row(decision, draft(decision, None, Clues()))
            self.store.complete(
                _stored(row), {"failure": type(error).__name__}, failed=type(error).__name__
            )
            return True
        failure = processed.audit.failure
        self.store.complete(_stored(processed.row), _audit(processed), failed=failure)
        return True


def _stored(row: PredictionRow) -> StoredResult:
    return StoredResult(
        row.Id_pedido,
        row.acao.value,
        row.Protocolo,
        row.Arquivo,
        row.Justificativa,
        row.resposta_rascunho,
    )


def _audit(processed: Processed) -> dict:
    audit = processed.audit
    return {
        k: (list(v) if isinstance(v, tuple) else v)
        for k, v in audit.__dict__.items()
        if k != "notes"
    }


def export_csv(store: ExecutionStore, expected_ids: set[str], destination: Path) -> int:
    """Valida IDs (sem faltas/extras/duplicatas) e linhas antes de escrever, em UTF-8."""
    resolve_mode(store.mode)
    state = store.status()
    if state["suspensao"] is not None:
        raise ExportError(f"lote suspenso: {state['suspensao']['causa']}; use a exportação parcial")
    if state["retencoes_abertas"]:
        raise ExportError("há pedidos retidos para conciliação ou deliberação do operador")
    results = store.results()
    ids = [r.request_id for r in results]
    if len(ids) != len(set(ids)):
        raise ExportError("IDs duplicados")
    if set(ids) != expected_ids:
        raise ExportError("IDs divergem do conjunto esperado")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for item in results:
        row = PredictionRow.model_validate(
            {
                "Id_pedido": item.request_id,
                "acao": item.acao,
                "Protocolo": item.protocolo,
                "Arquivo": item.arquivo,
                "Justificativa": item.justificativa,
                "resposta_rascunho": item.resposta_rascunho,
            },
            strict=False,
        )
        validate_draft_shape(
            row.resposta_rascunho,
            row.acao,
            forbidden=(*row.Protocolo.split(" | "), row.Arquivo),
        )
        writer.writerow(row.model_dump(mode="json").values())
    destination.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    return len(results)


PARTIAL_SUFFIX = ".PARCIAL.csv"


def export_partial(store: ExecutionStore, destination: Path) -> dict:
    """Exporta apenas decisões concluídas, em arquivo e manifesto marcados como INCOMPLETOS.

    Nunca produz o nome do lote final: o destino deve terminar em ``.PARCIAL.csv`` e o
    manifesto lateral lista causa, pendentes, interrompidos e retidos.
    """
    if not destination.name.endswith(PARTIAL_SUFFIX):
        raise ExportError(f"o arquivo parcial deve terminar em {PARTIAL_SUFFIX}")
    results = store.results()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for item in results:
        row = PredictionRow.model_validate(
            {
                "Id_pedido": item.request_id,
                "acao": item.acao,
                "Protocolo": item.protocolo,
                "Arquivo": item.arquivo,
                "Justificativa": item.justificativa,
                "resposta_rascunho": item.resposta_rascunho,
            },
            strict=False,
        )
        writer.writerow(row.model_dump(mode="json").values())
    destination.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    status = store.status()
    manifest = {
        "estado": "INCOMPLETO_NAO_E_LOTE_FINAL",
        "linhas_concluidas": len(results),
        "contagens": status["contagens"],
        "suspensao": status["suspensao"],
        "retencoes_abertas": status["retencoes_abertas"],
    }
    destination.with_name(destination.name + ".manifesto.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest
