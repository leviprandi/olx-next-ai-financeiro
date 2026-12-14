"""Entrada manual do candidato para ingestão e diagnóstico agregado do Pacote 1A."""

import argparse
import json
import os
import pwd
import time
from collections import Counter
from pathlib import Path

from evaluation.private_run import external_path
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.request import Request
from olx_finance.contracts.retrieval import CoverageStatus
from olx_finance.data.retrieval import SQLiteRetrieval
from olx_finance.data.store import FinancialStore, build, check_integrity


def inventory(store: FinancialStore) -> dict:
    with store.read() as db:
        check_integrity(db)
        return {
            "fontes": dict(db.execute("SELECT kind,count(*) FROM sources GROUP BY kind")),
            "fontes_indisponiveis": dict(
                db.execute(
                    "SELECT s.kind,count(DISTINCT s.file_id) FROM sources s JOIN issues i "
                    "ON i.file_id=s.file_id WHERE json_extract(i.payload,'$.kind')='fonte_indisponivel' "
                    "GROUP BY s.kind"
                )
            ),
            "ocorrencias_por_layout": dict(
                db.execute("SELECT layout,count(*) FROM occurrences GROUP BY layout")
            ),
            "ocorrencias": dict(
                db.execute("SELECT state,count(*) FROM occurrences GROUP BY state")
            ),
            "pagamentos_logicos": db.execute(
                "SELECT count(*) FROM payments WHERE protocol IS NOT NULL"
            ).fetchone()[0],
            "auxiliares_sem_protocolo": db.execute(
                "SELECT count(*) FROM payments WHERE protocol IS NULL"
            ).fetchone()[0],
            "defeitos": dict(db.execute("SELECT code,count(*) FROM issues GROUP BY code")),
            "cadastros": dict(db.execute("SELECT kind,count(*) FROM catalog GROUP BY kind")),
            "qualidade": {
                field: dict(
                    db.execute(
                        "SELECT json_extract(facts,?),count(*) FROM occurrences GROUP BY 1",
                        (f"$.{field}.quality",),
                    )
                )
                for field in (
                    "protocol",
                    "supplier_id",
                    "supplier_name",
                    "payment_date",
                    "amount_cents",
                    "cost_center",
                    "copy_number",
                )
            },
        }


def ingest(args):
    started = time.perf_counter_ns()
    root, output = external_path(args.root), external_path(args.db)
    encoding = json.loads(external_path(args.encodings).read_text()) if args.encodings else None
    build(root, output, encodings=encoding)
    return inventory(FinancialStore(output)) | {
        "tempo_ms": (time.perf_counter_ns() - started) // 1_000_000
    }


def measure(store, cases):
    retrieval = SQLiteRetrieval(store)
    metrics = Counter()
    with store.read() as db:
        all_fragments = db.execute(
            "SELECT count(*) FROM issues WHERE "
            "occurrence_id IS NOT NULL "
            "OR (occurrence_id IS NULL AND file_id IN (SELECT file_id FROM sources WHERE kind!='catalog'))"
        ).fetchone()[0]
        for request, interpretation in cases:
            found = retrieval.retrieve_in_snapshot(db, request, interpretation)
            scoped = next(item for item in found.coverage if item.query == "lacunas")
            metrics["pedidos"] += 1
            metrics["consultas_pendentes_ou_falhas"] += sum(
                item.status in (CoverageStatus.PENDING, CoverageStatus.FAILED)
                for item in found.coverage
            )
            if scoped.status != CoverageStatus.EXECUTED:
                continue
            metrics["pedidos_com_consulta_de_lacunas"] += 1
            with_scope = len(scoped.issue_ids)
            metrics["pedidos_com_lacuna_relevante"] += bool(with_scope)
            metrics["pedidos_com_lacuna_sem_escopo"] += any(
                issue.issue_id in scoped.issue_ids and issue.scope is None for issue in found.issues
            )
            metrics["pedidos_em_que_escopo_excluiu_lacunas"] += with_scope < all_fragments
            metrics["pedidos_sem_lacuna_relevante_com_lacuna_global"] += (
                with_scope == 0 < all_fragments
            )
            metrics["lacunas_excluidas_por_pedido_somadas"] += all_fragments - with_scope
            metrics["duracao_consulta_lacunas_ms"] += scoped.duration_ms
    return dict(metrics) | {"lacunas_no_snapshot": all_fragments}


def compare(args):
    directory = external_path(args.split)
    freeze = json.loads((directory / "concluido.json").read_text())
    split = json.loads((directory / "split.json").read_text())
    development = set(split["development"])
    holdout = set(split["holdout"])
    if freeze.get("version") != 1 or split.get("version") != 1 or development & holdout:
        raise ValueError("particao_invalida")
    cases = {}
    with external_path(args.cases).open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            request = Request.model_validate_json(json.dumps(row["request"]))
            if request.request_id not in development or request.request_id in cases:
                raise ValueError("pedido_fora_do_desenvolvimento_ou_repetido")
            interpretation = InterpretedRequest.model_validate_json(
                json.dumps(row["interpretation"])
            )
            interpretation.verify_evidence(request.text)
            cases[request.request_id] = request, interpretation
    if not cases:
        raise ValueError("amostra_vazia")
    return measure(FinancialStore(external_path(args.db)), cases.values())


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    ingest_parser = commands.add_parser("ingerir")
    ingest_parser.add_argument("--root", type=Path, required=True)
    ingest_parser.add_argument("--db", type=Path, required=True)
    ingest_parser.add_argument("--encodings", type=Path)
    ingest_parser.set_defaults(run=ingest)
    inspect_parser = commands.add_parser("diagnosticar")
    inspect_parser.add_argument("--db", type=Path, required=True)
    inspect_parser.set_defaults(run=lambda args: inventory(FinancialStore(external_path(args.db))))
    compare_parser = commands.add_parser("medir-lacunas")
    compare_parser.add_argument("--db", type=Path, required=True)
    compare_parser.add_argument("--split", type=Path, required=True)
    compare_parser.add_argument("--cases", type=Path, required=True)
    compare_parser.set_defaults(run=compare)
    args = parser.parse_args()
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Execução privada reservada ao candidato fora da conta DEV.")
    try:
        print(json.dumps(args.run(args), ensure_ascii=False, sort_keys=True))
    except Exception as error:
        raise SystemExit(
            json.dumps({"estado": "falhou", "excecao": type(error).__name__})
        ) from None


if __name__ == "__main__":
    main()
