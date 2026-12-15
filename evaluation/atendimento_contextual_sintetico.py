"""Mede o runner com inferência real no mesmo SQLite sintético com defeitos."""

import argparse
import json
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from olx_finance.agent.inference import InferenceSettings, OllamaBackend, _local_call
from olx_finance.contracts.policy import Action, DecisionReason
from olx_finance.contracts.request import Channel, Request
from olx_finance.execution.integration import sqlite_pipeline
from olx_finance.execution.runner import BatchRunner, export_csv
from olx_finance.execution.store import ExecutionStore
from tests.test_atendimento_contextual import P5, P7, P8, contextual_files
from tests.test_finance_data import P1, P2, REFERENCE, dataset
from tests.test_pacote2c import rebuilt

TECH = "um@example.test"
HR = "dois@example.test"
CASES = {
    "duplicata_contextual": (
        "Quero o comprovante do pagamento de R$ 640,10 em 08/09/2026.",
        TECH,
        Action.SEND,
        DecisionReason.AUTHORIZED,
    ),
    "conflito": (
        f"Preciso do comprovante {P8}.",
        TECH,
        Action.ESCALATE,
        DecisionReason.CONFLICT,
    ),
    "segunda_via": (
        f"Preciso do comprovante {P1}.",
        TECH,
        Action.SEND,
        DecisionReason.AUTHORIZED,
    ),
    "fallback": (
        f"Preciso do comprovante {P7}.",
        TECH,
        Action.SEND,
        DecisionReason.AUTHORIZED,
    ),
    "negado_outra_area": (
        f"Preciso do comprovante {P7}.",
        HR,
        Action.ESCALATE,
        DecisionReason.ACCESS_DENIED,
    ),
    "folha_autorizada": (
        f"Preciso do comprovante {P5}.",
        HR,
        Action.SEND,
        DecisionReason.AUTHORIZED,
    ),
    "folha_negada": (
        f"Preciso do comprovante {P5}.",
        TECH,
        Action.ESCALATE,
        DecisionReason.ACCESS_DENIED,
    ),
    "ambiguidade_mista": (
        "Quero o comprovante da Aurora Píxel de novembro de 2026 no valor de R$ 230,00.",
        TECH,
        Action.CLARIFY,
        DecisionReason.AMBIGUITY,
    ),
    "insuficiente": (
        "Quero o comprovante de pagamento da Aurora Píxel.",
        TECH,
        Action.CLARIFY,
        DecisionReason.CLARIFICATION,
    ),
    "ausencia": (
        "Preciso do comprovante PAG-2026-000999.",
        TECH,
        Action.ESCALATE,
        DecisionReason.NO_MATCH,
    ),
    "identidade_da_ocorrencia_ausente": (
        f"Preciso do comprovante {P2}.",
        HR,
        Action.ESCALATE,
        DecisionReason.QUALITY,
    ),
    "identidade_do_solicitante_invalida": (
        f"Preciso do comprovante {P7}.",
        "fora@example.test",
        Action.ESCALATE,
        DecisionReason.INVALID_IDENTITY,
    ),
}


class MeasuredBackend:
    def __init__(self, local):
        self.local = local
        self.calls = 0
        self.investigation_prompts = 0

    def chat(self, system, user, schema):
        self.calls += 1
        if user.startswith("{"):
            payload = json.loads(user)
            if "resumos_autorizados" in payload:
                self.investigation_prompts += 1
                assert payload["resumos_autorizados"] == []
                assert all(
                    token not in user for token in ("conta-sintetica", "CC-RH-02", "990000009")
                )
        return self.local.chat(system, user, schema)


def run(root, settings):
    start = time.perf_counter()
    store = rebuilt(dataset.__wrapped__(root), contextual_files(investigation=True))
    elapsed_etl = time.perf_counter() - start
    local = OllamaBackend(settings)
    backend = MeasuredBackend(local)
    requests = {
        rid: Request(
            request_id=rid, text=text, requester=store.requester(Channel.CSV, sender, REFERENCE)
        )
        for rid, (text, sender, _, _) in CASES.items()
    }
    pipeline = sqlite_pipeline(store, backend)
    with closing(
        ExecutionStore(
            root / "execucao.db",
            {"snapshot": store.snapshot(), "modelo": settings.model_dump(mode="json")},
        )
    ) as execution:
        execution.enqueue(requests)
        started = time.perf_counter()
        BatchRunner(execution, pipeline, requests.__getitem__).run()
        elapsed = time.perf_counter() - started
        records = {
            rid: json.loads(raw)
            for rid, raw in execution.db.execute("SELECT request_id,audit FROM results")
        }
        predictions = {row.request_id: row for row in execution.results()}
        assert export_csv(execution, set(requests), root / "somente-fixtures.csv") == len(requests)
    results = {}
    for rid, record in records.items():
        row = predictions[rid]
        ev = record.get("evidence", {})
        results[rid] = {
            "acao": row.acao,
            "motivo": record.get("reason"),
            "esperado": [CASES[rid][2], CASES[rid][3]],
            "acerto": (row.acao, record.get("reason")) == CASES[rid][2:],
            "interpretacoes": record.get("interpretation_attempts"),
            "ferramentas": record.get("tool_calls", ()),
            "antes": ev.get("acao_antes_da_investigacao"),
            "equivalencia": any(i["kind"] == "duplicata_verificada" for i in ev.get("issues", ())),
            "conflitos": len(ev.get("conflicts", ())),
            "protocolo": bool(row.protocolo),
            "arquivo": row.arquivo if row.acao == Action.SEND else bool(row.arquivo),
            "segundos_pipeline": round(record.get("seconds", 0), 3),
        }
    with store.read() as db:
        defects = db.execute("SELECT count(*) FROM occurrences WHERE protocol IS NULL").fetchone()[
            0
        ]
    return {
        "ollama": _local_call(settings.port, "/api/version", None, 5)["version"],
        "configuracao": settings.model_dump(mode="json"),
        "pedidos": len(requests),
        "ocorrencias_sem_protocolo": defects,
        "acoes": dict(Counter(row.acao for row in predictions.values())),
        "chamadas": backend.calls,
        "prompts_investigativos": backend.investigation_prompts,
        "tokens": {
            "entrada": sum(r.get("prompt_tokens", 0) for r in records.values()),
            "saida": sum(r.get("output_tokens", 0) for r in records.values()),
        },
        "segundos_etl": round(elapsed_etl, 3),
        "segundos_lote": round(elapsed, 3),
        "latencia_media_lote_s": round(elapsed / len(requests), 3),
        "pedidos_por_minuto": round(len(requests) * 60 / elapsed, 2),
        "casos": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11437)
    parser.add_argument("--digest", required=True)
    args = parser.parse_args()
    settings = InferenceSettings(port=args.port, model="qwen3.5:9b-q4_K_M", digest=args.digest)
    with TemporaryDirectory(prefix="atendimento-contextual-") as folder:
        result = run(Path(folder), settings)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    recovered = result["casos"]["duplicata_contextual"]
    conflict = result["casos"]["conflito"]
    assert recovered["ferramentas"] == ["consultar_lacunas"] and recovered["equivalencia"]
    assert recovered["acao"] == Action.SEND and recovered["antes"] == Action.ESCALATE
    assert conflict["ferramentas"] == ["consultar_lacunas"] and conflict["conflitos"]
    assert conflict["acao"] == Action.ESCALATE
    assert {"enviar", "pedir_informacao", "escalar"} == result["acoes"].keys()
    assert all(item["acerto"] for item in result["casos"].values())


if __name__ == "__main__":
    main()
