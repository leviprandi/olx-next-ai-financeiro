"""Execução privada v1.3: avaliação dos 200 rotulados e lote dos 7.800, em ambiente privado.

Roda somente fora da conta DEV sintética (que nunca vê dados oficiais). O gabarito não entra no
pipeline, na configuração nem no prompt: só é lido depois, para avaliar as previsões já gravadas.
A credencial chega pelo descritor 3 e o livro financeiro é o mesmo da conta, em ``--livro``.
"""

import argparse
import csv
import json
import os
import pwd
import stat
import time
from contextlib import closing
from pathlib import Path

from evaluation.pacote2 import (
    evaluate_results,
    parse_authorizations,
    read_gold,
    scan_requests,
    selected_ids,
    summarize_run,
)
from evaluation.private_run import external_path
from olx_finance.agent.impediment import BatchSuspended
from olx_finance.agent.native import load_skill
from olx_finance.agent.openrouter import (
    BudgetError,
    FinancialHTTP,
    OpenRouterBackend,
    profile,
)
from olx_finance.contracts.policy import CSV_HEADER, PredictionRow
from olx_finance.execution.candidate import candidate_identity
from olx_finance.execution.integration import load_readonly_snapshot, sqlite_pipeline
from olx_finance.execution.runner import BatchRunner, ExportError, export_csv, export_partial
from olx_finance.execution.store import ExecutionStore, fingerprint
from olx_finance.policy.mode import POLICY_REVISION

LABELED = 200
EXPOSURE = (
    "Os 200 rotulados tiveram exposição histórica aos rótulos durante o desenvolvimento: não são "
    "avaliação cega nem independente. Não há acurácia para os pedidos sem gabarito."
)


def private_backend(ledger_path: Path) -> OpenRouterBackend:
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise BudgetError("dados oficiais nunca são processados na conta DEV sintética")
    os.umask(0o077)
    with os.fdopen(3, "r", encoding="ascii") as stream:
        file = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(file.st_mode)
            or stat.S_IMODE(file.st_mode) != 0o600
            or file.st_uid != os.getuid()
            or file.st_nlink != 1
        ):
            raise BudgetError("descritor da credencial não é um arquivo dedicado 600")
        secret = stream.read(512).strip()
    transport = FinancialHTTP(secret)
    return OpenRouterBackend(transport, transport.ledger(ledger_path))


def execute_batch(
    *,
    store,
    backend,
    requests: dict,
    ids: set[str],
    execution: Path,
    out: Path,
    phase: str,
    workers: int = 4,
    limit: int | None = None,
    investigation_enabled: bool = True,
) -> dict:
    """Processa ``ids`` com o runner supervisionado; nunca recebe o gabarito."""
    config = batch_config(store, requests, ids, phase, workers, investigation_enabled)
    return _run_batch(
        store,
        backend,
        requests,
        ids,
        execution,
        out,
        phase,
        workers,
        limit,
        investigation_enabled,
        config,
    )


def batch_config(store, requests, ids, phase, workers=4, investigation_enabled=True) -> dict:
    return {
        "fase": phase,
        "snapshot": store.snapshot(),
        "perfil": profile(),
        "perfil_investigacao": profile("investigacao") if investigation_enabled else None,
        "investigacao_complementar": investigation_enabled,
        "concorrencia": workers,
        "revisao_politica": POLICY_REVISION,
        "pedidos": fingerprint({key: requests[key].model_dump(mode="json") for key in sorted(ids)}),
        "identidade_candidato": candidate_identity(
            skill_sha256=load_skill()[1], snapshot=store.snapshot()
        ),
    }


def export_checkpoints(
    *, store, requests, ids, execution: Path, out: Path, phase: str, investigation_enabled: bool
) -> dict:
    """Exporta só o que já está persistido, sem provedor; a mesma configuração é exigida."""
    if not execution.exists():
        raise SystemExit("banco de execução inexistente")
    config = batch_config(store, requests, ids, phase, 4, investigation_enabled)
    with closing(ExecutionStore(execution, config)) as queue:
        out.mkdir(parents=True, exist_ok=True)
        return export_partial(queue, out / f"predicoes-{phase}.PARCIAL.csv")


def _run_batch(
    store,
    backend,
    requests,
    ids,
    execution,
    out,
    phase,
    workers,
    limit,
    investigation_enabled,
    config,
) -> dict:
    with closing(ExecutionStore(execution, config)) as queue:
        queue.enqueue(sorted(ids))
        done = len(queue.results())
        runner = BatchRunner(
            queue,
            sqlite_pipeline(store, backend, investigation_enabled=investigation_enabled),
            requests.__getitem__,
            workers=workers,
            worker_factory=lambda: sqlite_pipeline(
                store, backend.independent_session(), investigation_enabled=investigation_enabled
            ),
        )
        started = time.perf_counter()
        suspended = None
        try:
            runner.run(limit=limit)
        except BatchSuspended as error:
            suspended = {"causa": error.cause, "detalhe": error.detail}
        except KeyboardInterrupt:
            # o runner já drenou os pedidos em voo e gravou os checkpoints; só se exporta o parcial
            suspended = {"causa": "interrompido", "detalhe": "ctrl_c do operador"}
        elapsed = time.perf_counter() - started
        status = queue.status()
        report = {
            "fase": phase,
            "estado": "completo" if status["completo"] and suspended is None else "INCOMPLETO",
            "suspensao": suspended or status["suspensao"],
            "fila": status["contagens"],
            "retencoes_abertas": status["retencoes_abertas"],
            "desempenho": summarize_run(queue, elapsed, len(queue.results()) - done),
            "contabilidade": backend.ledger.summary(),
            "investigacao_complementar": investigation_enabled,
            "configuracao_execucao": fingerprint(config),
        }
        out.mkdir(parents=True, exist_ok=True)
        if report["estado"] == "completo":
            export_csv(queue, ids, out / f"predicoes-{phase}.csv")
        else:
            report["exportacao_parcial"] = export_partial(
                queue, out / f"predicoes-{phase}.PARCIAL.csv"
            )
        results = queue.results()
    report["_resultados"] = results
    return report


def evaluate(report: dict, gold: dict, authorized: dict, split: Path | None) -> dict:
    results = report.pop("_resultados")
    report["avaliacao_200"] = evaluate_results(results, gold, authorized)
    report["declaracao_de_exposicao"] = EXPOSURE
    if split is not None:
        for phase in ("desenvolvimento", "reserva"):
            ids, _ = selected_ids(split, phase)
            report[f"complementar_{phase}"] = evaluate_results(
                [item for item in results if item.request_id in ids], gold, authorized
            )
    return report


def validate_csv(path: Path, expected: set[str]) -> dict:
    """Confere cabeçalho, linhas válidas, IDs únicos e conjunto exato esperado."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header = next(reader)
        rows = list(reader)
    if tuple(header) != tuple(CSV_HEADER):
        raise ExportError("cabeçalho do CSV diverge do contrato")
    ids = [row[0] for row in rows]
    for row in rows:
        PredictionRow.model_validate(dict(zip(CSV_HEADER, row, strict=True)), strict=False)
    if len(ids) != len(set(ids)) or set(ids) != expected:
        raise ExportError("IDs do CSV divergem do conjunto esperado")
    return {"linhas": len(rows), "ids_unicos": len(set(ids)), "valido": True}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fase", choices=("avaliar-200", "oficial", "validar", "exportar-parcial"))
    for name in ("root", "db", "gold", "execucao", "saida", "livro"):
        parser.add_argument(f"--{name}", type=Path, required=name != "livro")
    parser.add_argument("--split", type=Path, help="partição 120/80 (análise complementar)")
    parser.add_argument("--auth", type=Path, help="verificação independente de autorizações")
    parser.add_argument("--privacidade-confirmada", action="store_true")
    parser.add_argument("--avaliacao-conferida", action="store_true", help="libera a fase oficial")
    parser.add_argument(
        "--sem-investigacao-llm",
        action="store_true",
        help="perfil contingencial, para uso com aprovação do candidato",
    )
    parser.add_argument("--csv", type=Path, help="CSV a validar (fase validar)")
    args = parser.parse_args()
    store = load_readonly_snapshot(external_path(args.db))
    requests, _, diagnostics = scan_requests(external_path(args.root), store)
    if diagnostics["falhas_individuais"] or diagnostics["falhas_sistemicas"]:
        raise SystemExit("pedidos incompatíveis: execute o preflight da origem")
    gold = {key: value[:3] for key, value in read_gold(external_path(args.gold)).items()}
    if len(gold) != LABELED or not gold.keys() <= requests.keys():
        raise SystemExit("rotulados ausentes da origem")
    ids = set(gold) if args.fase == "avaliar-200" else set(requests) - set(gold)
    if args.fase == "validar":
        print(json.dumps(validate_csv(args.csv, ids), ensure_ascii=False))
        return
    if args.fase == "exportar-parcial":
        manifest = export_checkpoints(
            store=store,
            requests=requests,
            ids=ids,
            execution=external_path(args.execucao),
            out=external_path(args.saida),
            phase="oficial",
            investigation_enabled=not args.sem_investigacao_llm,
        )
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return
    if not args.privacidade_confirmada:
        parser.error("exige confirmação das configurações de privacidade da conta")
    out = external_path(args.saida)
    if args.fase == "oficial" and not (
        args.avaliacao_conferida and (out / "avaliacao-avaliar-200.json").exists()
    ):
        parser.error("a fase oficial exige avaliação dos 200 concluída e conferida")
    ledger_path = external_path(args.livro) if args.livro else None
    if ledger_path is None:
        raise SystemExit("informe --livro (o mesmo livro financeiro da chave)")
    backend = private_backend(ledger_path)
    report = execute_batch(
        store=store,
        backend=backend,
        requests=requests,
        ids=ids,
        execution=external_path(args.execucao),
        out=out,
        phase=args.fase,
        investigation_enabled=not args.sem_investigacao_llm,
    )
    if args.fase == "avaliar-200" and report["estado"] == "completo":
        authorized = parse_authorizations(external_path(args.auth), ids) if args.auth else {}
        report = evaluate(
            report, gold, authorized, external_path(args.split) if args.split else None
        )
    report.pop("_resultados", None)
    report["conta_openrouter"] = backend.reconcile_account()
    (out / f"avaliacao-{args.fase}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str)
    )
    print(json.dumps(report["estado"]), json.dumps(report["contabilidade"]))
    if report["estado"] != "completo":
        raise SystemExit(3)


if __name__ == "__main__":
    main()
