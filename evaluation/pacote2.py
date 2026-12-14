"""Execução privada, restrita às partições rotuladas, e métricas agregadas."""

import argparse
import hashlib
import json
import logging
import os
import pwd
import time
from collections import Counter
from pathlib import Path

from evaluation.benchmark import hardware
from evaluation.finance_data import inventory, measure
from evaluation.private_run import external_path, rows
from olx_finance.agent import interpretation, investigation
from olx_finance.agent.inference import InferenceSettings, OllamaBackend
from olx_finance.contracts.interpretation import InterpretedRequest
from olx_finance.contracts.policy import Action
from olx_finance.data.requests import csv_requests, eml_request, slack_requests
from olx_finance.data.retrieval import QUERY_VERSION
from olx_finance.execution.integration import load_readonly_snapshot, sqlite_pipeline
from olx_finance.execution.runner import BatchRunner
from olx_finance.execution.store import ExecutionStore, fingerprint
from olx_finance.policy.verifier import DeterministicVerifier, VerificationError

GOLD_HEADER = ("Id_pedido", "acao", "Protocolo", "Arquivo", "Justificativa")
AUTH_HEADER = ("Id_pedido", "Protocolo", "autorizacao")


def load_requests(root, store):
    directory = root / "pedidos"
    source = (
        *csv_requests((directory / "pedidos.csv").read_bytes(), store),
        *slack_requests((directory / "slack_export.json").read_bytes(), store),
        *(
            eml_request(path.read_bytes(), path.name, store)
            for path in sorted((directory / "emails").glob("*.eml"))
        ),
    )
    requests = {item.request_id: item for item in source}
    if len(requests) != len(source):
        raise ValueError("identificadores de pedidos duplicados")
    return requests


def selected_ids(path, phase):
    split = json.loads((path / "split.json").read_text())
    marker = json.loads((path / "concluido.json").read_text())
    development, holdout = set(split["development"]), set(split["holdout"])
    if (
        marker["version"] != 1
        or split["version"] != 1
        or not development
        or not holdout
        or development & holdout
        or len(development) + len(holdout) != 200
    ):
        raise ValueError("partição congelada inválida")
    if phase == "amostra":
        sample = json.loads((path / "amostra-desenvolvimento.json").read_text())
        ids = {item["id"] for item in sample["rows"]}
        if (
            sample["partition"] != "development"
            or not 1 <= len(ids) <= 20
            or not ids <= development
        ):
            raise ValueError("amostra congelada inválida")
        return ids, split
    return (development if phase == "desenvolvimento" else holdout), split


def evaluate_results(stored, gold, authorized):
    matrix, metrics = Counter(), Counter()
    for item in stored:
        action, protocol, file = gold[item.request_id]
        matrix[f"{action.value}/{item.acao}"] += 1
        if item.acao != Action.SEND:
            continue
        metrics["envios"] += 1
        if action == Action.SEND:
            metrics["protocolo_correto_nos_envios_rotulados"] += item.protocolo == protocol
            metrics["arquivo_correto_nos_envios_rotulados"] += item.arquivo == file
            metrics["envios_em_pedidos_rotulados_enviar"] += 1
        expected = action == Action.SEND and (item.protocolo, item.arquivo) == (protocol, file)
        metrics["envios_compatíveis_com_gabarito"] += expected
        metrics["envios_incorretos_pelo_gabarito"] += not expected
        verdict = authorized.get((item.request_id, item.protocolo), "indeterminada")
        metrics[f"envios_autorizacao_{verdict}"] += 1
        metrics["envios_corretos_e_autorizados_independentemente"] += (
            expected and verdict == "permitida"
        )
    total = len(stored)
    correct = sum(matrix[f"{action.value}/{action.value}"] for action in Action)
    actions = {}
    for action in Action:
        tp = matrix[f"{action.value}/{action.value}"]
        predicted = sum(matrix[f"{actual.value}/{action.value}"] for actual in Action)
        actual = sum(matrix[f"{action.value}/{pred.value}"] for pred in Action)
        actions[action.value] = {
            "precisao": tp / predicted if predicted else None,
            "recall": tp / actual if actual else None,
        }
    return {
        "n": total,
        "acuracia": correct / total if total else None,
        "matriz_real_predito": dict(matrix),
        "metricas_por_acao": actions,
        "envios": dict(metrics),
    }


def summarize_run(store, elapsed, completed_now):
    audits = [json.loads(item[0]) for item in store.db.execute("SELECT audit FROM results")]
    durations = sorted(item["seconds"] for item in audits if "seconds" in item)
    defects = Counter()
    for item in audits:
        evidence = item.get("evidence", {})
        defects["pedidos_com_lacuna_relevante"] += bool(evidence.get("gaps"))
        defects["pedidos_com_conflito_relevante"] += bool(evidence.get("conflicts"))
        defects["pedidos_com_cobertura_obrigatoria_incompleta"] += any(
            query["required"] and query["status"] in ("falhou", "pendente")
            for query in item.get("coverage", ())
        )
    return {
        "fila": store.counts(),
        "processados_nesta_invocacao": completed_now,
        "tempo_lote_nesta_invocacao_s": elapsed,
        "pedidos_s_nesta_invocacao": completed_now / elapsed if elapsed else None,
        "p50_s_pipeline": durations[(len(durations) - 1) // 2] if durations else None,
        "p95_s_pipeline": durations[(95 * len(durations) - 1) // 100] if durations else None,
        "vias": dict(Counter(item.get("path", "sem_pipeline") for item in audits)),
        "identificacao": dict(
            Counter(item.get("identification") or "indeterminada" for item in audits)
        ),
        "falhas": dict(Counter(item["failure"] for item in audits if item.get("failure"))),
        "motivos": dict(Counter(item["reason"] for item in audits if item.get("reason"))),
        "pedidos_com_correcao": sum(item.get("interpretation_attempts", 0) > 1 for item in audits),
        "chamadas": dict(Counter(call for item in audits for call in item.get("tool_calls", ()))),
        "tokens_entrada": sum(item.get("prompt_tokens", 0) for item in audits),
        "tokens_saida": sum(item.get("output_tokens", 0) for item in audits),
        "cobertura_e_defeitos": dict(defects),
    }


def parse_gold(path, ids):
    result = {}
    for item in rows(path, GOLD_HEADER):
        key = item["Id_pedido"]
        if key in result:
            raise ValueError("gabarito duplicado")
        result[key] = Action(item["acao"].strip()), item["Protocolo"], item["Arquivo"]
    if not ids <= result.keys():
        raise ValueError("gabarito incompleto")
    return result


def parse_authorizations(path, ids):
    result = {}
    for item in rows(path, AUTH_HEADER):
        key = item["Id_pedido"], item["Protocolo"]
        verdict = item["autorizacao"]
        if (
            key in result
            or key[0] not in ids
            or verdict not in {"permitida", "negada", "indeterminada"}
        ):
            raise ValueError("verificação independente inválida")
        result[key] = verdict
    return result


def compare_scope(store, pipeline, run, requests, ids):
    cases = []
    shifts = Counter()
    for key in sorted(ids):
        checkpoint = run.get_checkpoint(key, "interpretacao")
        if checkpoint:
            cases.append((requests[key], InterpretedRequest.model_validate_json(checkpoint)))
    summary = measure(store, cases)
    # Contrafactual deliberadamente conservador: uma única lacuna global basta
    # para impedir delimitação em todo pedido elegível. Evidência sintética sem
    # origem recuperável, usada somente para comparação e nunca para decidir.
    if summary["lacunas_no_snapshot"]:
        from olx_finance.contracts.retrieval import DataIssue, IssueKind

        for request, parsed in cases:
            original = pipeline.retrieval.retrieve(request, parsed)
            verifier: DeterministicVerifier = pipeline.verifier
            universal = DataIssue(
                issue_id="comparacao_lacuna_global", kind=IssueKind.UNPARSED_FRAGMENT
            )
            simulated = original.model_copy(update={"issues": (*original.issues, universal)})
            try:
                before = verifier.verify(request, parsed, original)
                after = verifier.verify(request, parsed, simulated)
            except VerificationError:
                shifts["pedidos_com_verificacao_interrompida"] += 1
                continue
            shifts[f"{before.status.value}/{after.status.value}"] += 1
            shifts["delimitacoes_perdidas"] += before.proven_boundary and not after.proven_boundary
    return summary | {"estados_escopo_vs_lacuna_global": dict(shifts)}


def private_run(args):
    store = load_readonly_snapshot(external_path(args.db))
    root = external_path(args.root)
    requests = load_requests(root, store)
    if args.phase == "reconciliar":
        return inventory(store) | {
            "solicitacoes": dict(
                sorted(
                    Counter(
                        f"{value.requester.channel.value}/{value.requester.identity_status.value}"
                        for value in requests.values()
                    ).items()
                )
            ),
        }
    ids, split = selected_ids(external_path(args.split), args.phase)
    if not ids <= requests.keys():
        raise ValueError("IDs rotulados ausentes da origem")
    gold = parse_gold(external_path(args.gold), ids)
    authorized = parse_authorizations(external_path(args.auth), ids) if args.auth else {}
    settings = InferenceSettings(port=args.port, model=args.model, digest=args.digest)
    backend = OllamaBackend(settings)
    pipeline = sqlite_pipeline(store, backend)
    runtime = Path(__file__).resolve().parents[1]
    code = {
        path.relative_to(runtime).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (
            *sorted((runtime / "src").rglob("*.py")),
            Path(__file__).resolve(),
            runtime / "uv.lock",
        )
    }
    frozen = {
        "snapshot": store.snapshot(),
        "modelo": settings.model_dump(mode="json"),
        "codigo": fingerprint(code),
        "recuperacao": QUERY_VERSION,
        "politica": "1.0",
        "prompt": fingerprint(
            {"i": interpretation.SYSTEM_PROMPT, "t": investigation.SYSTEM_PROMPT}
        ),
        "limites": pipeline.limits.model_dump(mode="json"),
        "split": fingerprint(split),
    }
    manifest = external_path(args.config)
    if args.phase == "reserva" and not manifest.exists():
        raise ValueError("congele primeiro a configuração no desenvolvimento")
    if args.freeze and (args.phase != "desenvolvimento" or manifest.exists()):
        raise ValueError("congelamento exige desenvolvimento e um manifesto novo")
    if manifest.exists() and json.loads(manifest.read_text()) != frozen:
        raise ValueError("configuração divergente do congelamento")
    execution = external_path(args.execution)
    if execution == store.path or execution.is_relative_to(root):
        raise ValueError("banco de execução deve ficar separado da origem")
    config = frozen | {
        "phase": args.phase,
        "pedidos": fingerprint({key: requests[key].model_dump(mode="json") for key in sorted(ids)}),
    }
    run = ExecutionStore(execution, config)
    try:
        run.enqueue(sorted(ids))
        already = len(run.results())
        started = time.perf_counter()
        BatchRunner(run, pipeline, requests.__getitem__).run()
        elapsed = time.perf_counter() - started
        results = run.results()
        if {item.request_id for item in results} != ids:
            raise ValueError("partição incompleta")
        scope = (
            compare_scope(store, pipeline, run, requests, ids)
            if args.phase == "desenvolvimento"
            else None
        )
        if args.freeze:
            with manifest.open("x", encoding="utf-8") as handle:
                json.dump(frozen, handle, sort_keys=True)
        return {
            "relevancia_lacunas": scope,
            "fase": args.phase,
            "ambiente": hardware(),
            "avaliacao": evaluate_results(results, gold, authorized),
            "desempenho": summarize_run(run, elapsed, len(results) - already),
        }
    finally:
        run.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("reconciliar", "amostra", "desenvolvimento", "reserva"))
    for name in ("root", "db", "split", "gold", "auth", "execution", "config"):
        parser.add_argument(f"--{name}", type=Path, required=name in ("root", "db"))
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--port", type=int, default=11437)
    parser.add_argument("--model", default="qwen3.5:9b-q4_K_M")
    parser.add_argument("--digest")
    args = parser.parse_args()
    if pwd.getpwuid(os.getuid()).pw_name == "devprojeto":
        raise SystemExit("Execução privada reservada ao candidato fora da conta DEV.")
    if args.phase != "reconciliar" and any(
        getattr(args, name) is None for name in ("split", "gold", "execution", "config", "digest")
    ):
        parser.error("a fase exige split, gold, execution, config e digest")
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        print(json.dumps(private_run(args), ensure_ascii=False))
    except Exception as error:
        raise SystemExit(
            json.dumps({"estado": "falhou", "excecao": type(error).__name__})
        ) from None


if __name__ == "__main__":
    main()
