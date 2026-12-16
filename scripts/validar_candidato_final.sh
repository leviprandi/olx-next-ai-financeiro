#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export PYTHONPATH="src:."

modo=${1:---offline}
case "$modo" in
  --offline|--avaliar-200|--conferir) ;;
  *) printf 'Uso: bash %s [--offline|--avaliar-200|--conferir]\n' "$0" >&2; exit 2 ;;
esac

conferir_envios() {
  : "${GOLD:?Informe o caminho do gabarito}"
  : "${AUTH:?Informe o CSV privado com os pareceres independentes}"
  uv run --locked python - "$1" "$GOLD" "$AUTH" <<'PY'
import csv
import json
import sys
from pathlib import Path

from evaluation.lote_privado import validate_csv
from evaluation.pacote2 import evaluate_results, parse_authorizations, read_gold
from olx_finance.execution.store import StoredResult

predictions, labels, authorizations = map(Path, sys.argv[1:])
gold = {key: value[:3] for key, value in read_gold(labels).items()}
if len(gold) != 200:
    raise SystemExit("gabarito deve conter os 200 pedidos")
validate_csv(predictions, set(gold))
with predictions.open(encoding="utf-8", newline="") as stream:
    results = [
        StoredResult(
            row["Id_pedido"], row["acao"], row["Protocolo"], row["Arquivo"],
            row["Justificativa"], row["resposta_rascunho"],
        )
        for row in csv.DictReader(stream)
    ]
reviews = parse_authorizations(authorizations, set(gold))
report = evaluate_results(results, gold, reviews)
print(json.dumps(report, ensure_ascii=False, indent=2))
metrics = report["envios"]
if any(metrics[key] for key in (
    "envios_incorretos_pelo_gabarito", "envios_autorizacao_negada",
    "envios_autorizacao_indeterminada", "envios_autorizacao_nao_verificada",
)):
    raise SystemExit("envios com divergência ou autorização independente pendente")
PY
}

if [[ "$modo" == --conferir ]]; then
  : "${RESULTADOS:?Informe o diretório impresso pela execução dos 200}"
  conferir_envios "$RESULTADOS/saida/predicoes-avaliar-200.csv"
  exit
fi

estado=${OLX_ESTADO_PRIVADO:-"$HOME/.local/state/olx-execucao-final"}
diagnostico="$estado/diagnostico-claude"
replay="$diagnostico/estado-final-0930/replay"
snapshot=${SNAPSHOT:-"$diagnostico/financeiro-v4.sqlite3"}
resultados=$(mktemp -d "$estado/candidato-final.XXXXXXXX")
printf 'Resultados privados em %s\n' "$resultados"

uv sync --locked
falhas=0
verificar() {
  local nome=$1
  shift
  if "$@"; then
    printf '%s passou\n' "$nome"
  else
    printf '%s falhou\n' "$nome" >&2
    falhas=1
  fi
}

comparar_caches() {
  local filtro='walk(if type == "object" then del(.duration_ms) else . end)'
  jq -e -cS "$filtro" "$replay/cache-v4.json" > "$resultados/cache-v4.normalizado.json" &&
    jq -e -cS "$filtro" "$replay/cache-v4b.json" > "$resultados/cache-v4b.normalizado.json" &&
    cmp -s "$resultados/cache-v4.normalizado.json" "$resultados/cache-v4b.normalizado.json"
}

avaliar_cache() {
  uv run --locked python "$replay/fast.py" \
    "$snapshot" "$replay/cache-v4.json" "$resultados/fast.json" \
    > "$resultados/fast.log" 2>&1
}

executar_replay() {
  uv run --locked python "$replay/replay.py" \
    "$snapshot" "$estado/exec-200-bb3c29b.db" "$resultados/replay.json" \
    > "$resultados/replay.log" 2>&1
}

verificar "Pytest" uv run --locked pytest -q
verificar "Ruff check" uv run --locked ruff check .
verificar "Ruff format" uv run --locked ruff format --check .
verificar "Equivalência cache-v4 e cache-v4b" comparar_caches
verificar "Avaliação rápida" avaliar_cache
verificar "Replay ponta a ponta" executar_replay
if (( falhas )); then
  exit 1
fi

if [[ "$modo" == --avaliar-200 ]]; then
  : "${ROOT:?Informe a raiz privada da base}"
  : "${GOLD:?Informe o caminho do gabarito}"
  : "${LIVRO:?Informe o livro financeiro existente}"
  : "${CRED:?Informe o arquivo 600 da credencial}"
  uv run --locked python -m evaluation.lote_privado avaliar-200 \
    --root "$ROOT" --db "$snapshot" --gold "$GOLD" \
    --execucao "$resultados/exec-200-contingencial.db" --saida "$resultados/saida" \
    --livro "$LIVRO" --privacidade-confirmada --sem-investigacao-llm 3<"$CRED" \
    > "$resultados/avaliar-200.log" 2>&1
  if [[ -n ${AUTH:-} && -f "$AUTH" ]]; then
    conferir_envios "$resultados/saida/predicoes-avaliar-200.csv"
  else
    printf 'Avaliação dos 200 concluída. Conferência independente pendente.\n' >&2
    exit 3
  fi
fi
