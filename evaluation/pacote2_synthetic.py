"""Confirmação congelada e desempenho integrado com uma base criada em disco."""

import argparse
import json
import tempfile
import time
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from evaluation import benchmark
from evaluation.pacote2 import summarize_run
from evaluation.synthetic import Suite, cases
from olx_finance.agent.inference import InferenceSettings, OllamaBackend
from olx_finance.agent.interpretation import SYSTEM_PROMPT
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.request import Channel, Request
from olx_finance.data.store import FinancialStore, build
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import BatchRunner
from olx_finance.execution.store import ExecutionStore
from olx_finance.policy.mode import OperationalMode, resolve_mode
from tests.test_finance_data import (
    CENTER,
    HEADER,
    P1,
    P2,
    P3,
    REFERENCE,
    TAX,
    TAX_OTHER,
    dataset,
    line,
    v1,
    workbook,
)

P4 = "PAG-2026-000004"


def synthetic_store(path):
    root, destination = dataset.__wrapped__(path)
    (root / "comprovantes/xml/misto.xml").write_text(
        f'<lote>{v1()}<Registro protocolo="{P1}" data="2026-09-08" vlr="-640.10" via="2" '
        f'emitido="2026-09-09"><Fav nome="Aurora Píxel" cnpj="{TAX}"/><CC>{CENTER}</CC>'
        "</Registro></lote>",
        encoding="utf-8",
    )
    (root / "comprovantes/txt/tabela.txt").write_text(
        "\n".join(
            (
                HEADER,
                line(P2, amount="150,00", name="Bosque Lunar", tax=TAX_OTHER, cc="CC-RH-02"),
                line(P3, amount="150,00", name="Aurora Píxel"),
                line(P4, amount="120,00", name="Aurora Píxel", cc="CC-ZZZ-88"),
            )
        ),
        encoding="utf-8",
    )
    (root / "comprovantes/excel/lote.xlsx").write_bytes(
        workbook(
            (
                "Lote",
                [
                    (
                        "Valor",
                        "Data de pagamento",
                        "Protocolo",
                        "CNPJ",
                        "Fornecedor",
                        "Via",
                        "Centro de custo",
                    ),
                    (150.00, date(2026, 9, 8), P2, TAX_OTHER, "Bosque Lunar", 1, "CC-RH-02"),
                ],
            )
        )
    )
    build(root, destination)
    return FinancialStore(destination)


OPERATIONAL_TEXTS = (
    f"Pode enviar o comprovante {P1} da Aurora Loja?",
    f"Pode enviar o comprovante {P1} da Bosque Lunar?",
    f"Por favor o comprovante {P1}, CNPJ 99.000.000/9000-10.",
    f"Preciso do comprovante {P1}, centro CC-TI-01.",
    f"Preciso do comprovante {P1}, centro CC-RH-02.",
    f"Solicito o comprovante {P2}.",
    f"Preciso do comprovante {P4}.",
    "Pode enviar o comprovante de R$ 150,00 de 08/09/2026?",
    "Envie o comprovante de Aurora Loja ou Bosque Lunar, de R$ 150,00.",
    "Comprovante de Aurora Píxel em 08/09/2026.",
    "Queria o comprovante do pagamento. Obrigado.",
    f"O comprovante é {P3}. Corrigindo, é {P1}.",
)


class FrozenPromptBackend:
    def __init__(self, backend):
        self.backend = backend
        self.schema = benchmark.CompactInterpretation.model_json_schema()

    def chat(self, system, user, schema):
        if system == SYSTEM_PROMPT:
            return self.backend.chat(benchmark.EXAMPLE_PROMPT, user, self.schema)
        return self.backend.chat(system, user, schema)


class CorrectionProbe:
    """Simula uma única rejeição de schema após a chamada real, só na coorte operacional."""

    def __init__(self, backend):
        self.backend = backend
        self.injected = False

    def chat(self, system, user, schema):
        reply = self.backend.chat(system, user, schema)
        if not self.injected and system == SYSTEM_PROMPT and user == OPERATIONAL_TEXTS[-1]:
            self.injected = True
            return replace(reply, content="{}")
        return reply


def run(path, settings, suite, *, mode=None):
    mode = resolve_mode(mode)
    started = time.perf_counter()
    store = synthetic_store(path)
    etl = time.perf_counter() - started
    backend = OllamaBackend(settings)
    confirmation = cases(Suite.CONFIRM) if suite == "confirmacao" else ()
    pipeline = sqlite_pipeline(
        store, FrozenPromptBackend(backend) if confirmation else CorrectionProbe(backend), mode=mode
    )
    texts = tuple(item.text for item in confirmation) if confirmation else OPERATIONAL_TEXTS
    requester = store.requester(Channel.CSV, "um@example.test", REFERENCE)
    requests = {
        f"sint-{index:03d}": Request(
            request_id=f"sint-{index:03d}", text=string, requester=requester
        )
        for index, string in enumerate(texts)
    }
    warmup = time.perf_counter()
    pipeline.process(
        Request(request_id="aquecimento", text="Quero o comprovante.", requester=requester)
    )
    warmup = time.perf_counter() - warmup
    execution = ExecutionStore(
        path / "execucao.db",
        {"suite": suite, "model": settings.model_dump(), "modo_operacional": mode.value},
    )
    try:
        execution.enqueue(requests)
        started = time.perf_counter()
        BatchRunner(execution, pipeline, requests.__getitem__).run()
        elapsed = time.perf_counter() - started
        counts = Counter()
        valid = 0
        for key, case in zip(requests, confirmation):
            saved = execution.get_checkpoint(key, "interpretacao")
            if saved:
                valid += 1
                counts.update(benchmark.score(case, InterpretedRequest.model_validate_json(saved)))
        return {
            "suite": suite,
            "ambiente": benchmark.hardware(),
            "etl_s": etl,
            "aquecimento_s": warmup,
            "semantica_p0": {"n": len(confirmation), "validas": valid, "acertos": dict(counts)}
            if confirmation
            else None,
            "medicao": summarize_run(execution, elapsed, len(requests)),
        }
    finally:
        execution.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("confirmacao", "operacional"))
    parser.add_argument("--port", type=int, default=11437)
    parser.add_argument("--model", default="qwen3.5:9b-q4_K_M")
    parser.add_argument("--digest", required=True)
    parser.add_argument("--modo", choices=tuple(OperationalMode))
    args = parser.parse_args()
    try:
        mode = resolve_mode(args.modo)
    except ValueError as error:
        parser.error(str(error))
    settings = InferenceSettings(port=args.port, model=args.model, digest=args.digest)
    with tempfile.TemporaryDirectory(prefix="olx-p2-sintetico-") as temporary:
        print(json.dumps(run(Path(temporary), settings, args.suite, mode=mode), ensure_ascii=False))


if __name__ == "__main__":
    main()
