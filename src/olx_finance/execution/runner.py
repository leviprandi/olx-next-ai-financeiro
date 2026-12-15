"""Processamento persistente com checkpoint de interpretação, retomada e exportação do CSV."""

import csv
import io
import logging
from collections.abc import Callable
from pathlib import Path

from olx_finance.agent.pipeline import AgentPipeline, Processed
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import CSV_HEADER, Action, PredictionRow
from olx_finance.contracts.request import Request
from olx_finance.output.templates import draft, to_row
from olx_finance.policy.clues import Clues
from olx_finance.policy.decision import technical_failure
from olx_finance.policy.mode import OperationalMode, resolve_mode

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
    ) -> None:
        if resolve_mode(pipeline.mode) != resolve_mode(store.mode):
            raise ConfigurationMismatch("modo_do_runner_divergente")
        self.store, self.pipeline, self.load_request = store, pipeline, load_request

    def run(self, limit: int | None = None) -> dict[str, int]:
        """Processa a fila (concorrência inicial 1). Uma falha não interrompe o lote."""
        if resolve_mode(self.pipeline.mode) != resolve_mode(self.store.mode):
            raise ConfigurationMismatch("modo_do_runner_divergente")
        done = 0
        while limit is None or done < limit:
            request_id = self.store.claim()
            if request_id is None:
                break
            self._process_one(request_id)
            done += 1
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
    mode = resolve_mode(store.mode)
    results = store.results()
    if mode == OperationalMode.CONTINGENCY and any(item.acao == Action.SEND for item in results):
        raise ExportError("resultado_com_envio_em_contingencia")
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
        writer.writerow(row.model_dump(mode="json").values())
    destination.write_text(buffer.getvalue(), encoding="utf-8", newline="")
    return len(results)
