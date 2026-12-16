"""Processamento persistente com checkpoint de interpretação, retomada e exportação do CSV."""

import csv
import io
import logging
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock

from olx_finance.agent.openrouter import OpenRouterBackend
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

    def run(self, limit: int | None = None) -> dict[str, int]:
        """Processa a fila com escrita exclusiva do coordenador."""
        if resolve_mode(self.pipeline.mode) != resolve_mode(self.store.mode):
            raise ConfigurationMismatch("modo_do_runner_divergente")
        if self.workers > 1:
            return self._concurrent(limit)
        done = 0
        while limit is None or done < limit:
            request_id = self.store.claim()
            if request_id is None:
                break
            self._process_one(request_id)
            done += 1
        return self.store.counts()

    def _concurrent(self, limit):
        events = SimpleQueue()
        interrupt = Event()
        active_lock = Lock()
        active = 0

        def work(request_id, saved):
            nonlocal active
            with active_lock:
                active += 1
                self.peak_workers = max(self.peak_workers, active)
            try:
                session = self.worker_factory()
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
                            self.store.claim() if limit is None or submitted < limit else None
                        )
                        if request_id is None:
                            exhausted = True
                            break
                        saved = self.store.get_checkpoint(request_id, "interpretacao")
                        pending[executor.submit(work, request_id, saved)] = request_id
                        submitted += 1
                    if not pending:
                        break
                    completed, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                    save_checkpoints()
                    for task in completed:
                        request_id = pending.pop(task)
                        try:
                            processed = task.result()
                        except Exception as exc:  # worker falhou antes de produzir resultado
                            log.warning("falha do worker: %s", type(exc).__name__)
                            decision = technical_failure(request_id)
                            row = to_row(decision, draft(decision, None, Clues()))
                            self.store.complete(
                                _stored(row),
                                {"failure": type(exc).__name__},
                                failed=type(exc).__name__,
                            )
                        else:
                            self.store.complete(
                                _stored(processed.row),
                                _audit(processed),
                                failed=processed.audit.failure,
                            )
            except KeyboardInterrupt:
                interrupt.set()
                wait(pending)
                raise
            finally:
                save_checkpoints()
        return self.store.counts()

    def _process_one(self, request_id: str) -> None:
        try:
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
        except Exception as error:  # noqa: BLE001 - registra tipo, não conteúdo, e conclui seguro
            log.warning("falha ao processar pedido: %s", type(error).__name__)
            decision = technical_failure(request_id)
            row = to_row(decision, draft(decision, None, Clues()))
            self.store.complete(
                _stored(row), {"failure": type(error).__name__}, failed=type(error).__name__
            )
            return
        failure = processed.audit.failure
        self.store.complete(_stored(processed.row), _audit(processed), failed=failure)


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
