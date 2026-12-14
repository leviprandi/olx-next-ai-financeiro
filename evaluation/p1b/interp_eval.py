"""Avalia o intérprete 1B (prompt + reconciliação) em suítes sintéticas, sem dados reais.

Usa o mesmo oráculo de ``evaluation.benchmark.score`` (critérios do Pacote 0) e a mesma
configuração de inferência (contexto 2048, 384 tokens, temperatura 0, seed 42), com a
concorrência escolhida. Imprime apenas agregados e categorias de erro sintéticas.
"""

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import fmean

from evaluation.benchmark import score
from evaluation.p1b.suites import SUITES
from olx_finance.agent.inference import InferenceSettings, OllamaBackend
from olx_finance.agent.interpretation import InterpretationFailure, Interpreter
from olx_finance.contracts.interpretation import MentionStatus


def run_case(interpreter: Interpreter, case):
    started = time.perf_counter()
    try:
        outcome = interpreter.interpret(case.text)
    except InterpretationFailure as error:
        return time.perf_counter() - started, None, str(error)
    return time.perf_counter() - started, outcome, None


def critical_errors(case, outcome) -> list[str]:
    """Erros que mudariam a busca: campo/literal/estado/precisão de mentions."""
    errors = []
    got = [(m.field, m.literal, m.status) for m in outcome.interpretation.mentions]
    expected = [(f, lit, st) for f, lit, _, st in case.mentions]
    active_got = {(f, lit) for f, lit, st in got if st == MentionStatus.AFFIRMED}
    active_exp = {(f, lit) for f, lit, st in expected if st == MentionStatus.AFFIRMED}
    if active_got - active_exp:
        errors.append("menção_ativa_indevida")
    if active_exp - active_got:
        errors.append("menção_ativa_omitida")
    status_got = {(f, lit): st for f, lit, st in got}
    for f, lit, st in expected:
        if st in (MentionStatus.NEGATED, MentionStatus.CORRECTED):
            if status_got.get((f, lit)) == MentionStatus.AFFIRMED:
                errors.append("exclusão_tratada_como_ativa")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--suite", choices=sorted(SUITES), required=True)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    backend = OllamaBackend(InferenceSettings(port=args.port, model=args.model, digest=args.digest))
    interpreter = Interpreter(backend)
    cases = SUITES[args.suite]()
    interpreter.interpret("Pode mandar o comprovante?")  # aquecimento fora da medição
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda c: run_case(interpreter, c), cases))
    elapsed = time.perf_counter() - start
    hits, repairs, failures, crit = Counter(), Counter(), Counter(), Counter()
    corrected = 0
    for case, (_, outcome, error) in zip(cases, results, strict=True):
        if outcome is None:
            failures[error] += 1
            continue
        hits.update(score(case, outcome.interpretation))
        repairs.update(outcome.repairs)
        corrected += outcome.corrected
        errs = critical_errors(case, outcome)
        crit.update(errs)
        if args.verbose and "tudo" not in score(case, outcome.interpretation):
            print("FALHA", case.text, sorted(set(outcome.repairs)), errs)
    latencies = sorted(r[0] for r in results)
    n = len(cases)
    print(
        json.dumps(
            {
                "suite": args.suite,
                "prompt": results[0][1].prompt_version if results[0][1] else None,
                "n": n,
                "validas": n - sum(failures.values()),
                "acertos": dict(hits),
                "reparos_deterministicos": dict(repairs),
                "correcoes_llm": corrected,
                "erros_criticos": dict(crit),
                "falhas": dict(failures),
                "tempo_s": round(elapsed, 2),
                "pedidos_por_s": round(n / elapsed, 3),
                "latencia_s": {
                    "media": round(fmean(latencies), 3),
                    "p50": latencies[(n + 1) // 2 - 1],
                    "p95": latencies[-max(1, round(n * 0.05))],
                },
                "tokens": {
                    "entrada": sum(r[1].prompt_tokens for r in results if r[1]),
                    "saida": sum(r[1].output_tokens for r in results if r[1]),
                },
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
