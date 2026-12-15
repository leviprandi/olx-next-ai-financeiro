#!/bin/bash
set -euo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $(id -un) != devprojeto ]] || fail "A retomada com dados do case é exclusiva da conta pessoal."
code=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$code"
mode=${1:-retomar}
case "$mode" in
  preflight|retomar|congelar|reserva|medir|autorizar) ;;
  *) fail "Use preflight, retomar, congelar, reserva, medir ou autorizar." ;;
esac

: "${OLX_BASE:?Informe a base extraída na conta pessoal.}"
: "${OLX_P2:?Informe o diretório usado na execução privada do Pacote 2.}"
base=$(cd "$OLX_BASE" && pwd -P)
previous=$(cd "$OLX_P2" && pwd -P)
local_path() {
  case "$1/" in
    "$code/"*|/Users/Shared/*|/) fail "Use diretórios privados fora da árvore do código e de /Users/Shared." ;;
  esac
}
local_path "$base"
local_path "$previous"
run="$previous/pacote2b"
case "$run/" in "$base/"*) fail "A execução deve ficar fora dos originais." ;; esac
[[ ! -L $run ]] || fail "O diretório de execução deve ser local e direto."
mkdir -p "$run/relatorios-revisar"
chmod 700 "$run" "$run/relatorios-revisar"
reports="$run/relatorios-revisar"
db=${OLX_DB:-"$previous/financeiro-p2.db"}
gold=${OLX_GOLD:-"$base/treino/respostas_treino.csv"}
split=${OLX_SPLIT:-"$run/split"}
if [[ -z ${OLX_SPLIT:-} && -f $previous/split/concluido.json ]]; then
  split="$previous/split"
fi
labels=${OLX_LABELS:-"$run/rotulos-agrupados.csv"}
if [[ -z ${OLX_LABELS:-} && -f $previous/rotulos-agrupados.csv ]]; then
  labels="$previous/rotulos-agrupados.csv"
fi
groups=${OLX_GROUPS:-"$run/id-grupo.csv"}
config="$run/config-congelada.json"
port=${OLX_OLLAMA_PORT:-11437}
model=qwen3.5:9b-q4_K_M
digest=56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90

p2() {
  PYTHONPATH="$code/src:$code" UV_NO_CONFIG=1 uv run --locked --offline --python 3.14.11 "$@"
}
cli() {
  p2 python -m evaluation.pacote2 "$@" --root "$base" --db "$db"
}
save() {
  local name=$1 target status=0
  shift
  target=$(mktemp "$reports/.relatorio.XXXXXX")
  "$@" > "$target" || status=$?
  if p2 python - "$target" "$reports/$name.json" <<'PY'
import json
import os
import sys
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
try:
    report = json.loads(source.read_text())
    if not isinstance(report, dict):
        raise ValueError
except (OSError, ValueError):
    raise SystemExit("A etapa não produziu um agregado válido.") from None
report.pop("ambiente", None)
source.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
os.replace(source, destination)
PY
  then
    printf '%s\n' "Agregado para revisão: $reports/$name.json"
  else
    rm -f "$target"
    return 1
  fi
  return "$status"
}

preflight() {
  local -a extra=()
  local phase candidate
  if [[ -n ${OLX_ENCODINGS:-} ]]; then
    extra+=(--encodings "$OLX_ENCODINGS")
  fi
  for phase in amostra desenvolvimento reserva; do
    extra+=(--checkpoint "$run/$phase.db")
  done
  for candidate in "$run/autorizacoes-desenvolvimento.csv" "$run/autorizacoes-amostra.csv" "$run/autorizacoes-reserva.csv"; do
    if [[ -f $candidate ]]; then
      phase=${candidate##*/autorizacoes-}
      extra+=(--check-authorization "${phase%.csv}" "$candidate")
    fi
  done
  cli preflight --gold "$gold" --split "$split" --labels "$labels" --groups "$groups" \
    --port "$port" --model "$model" --digest "$digest" ${extra[@]+"${extra[@]}"}
}

start_ollama() {
  local logfile index
  command -v ollama >/dev/null || fail "Ollama 0.40.22 e o peso local precisam estar disponíveis."
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    fail "Libere a porta local do Ollama antes da avaliação."
  fi
  logfile=$(mktemp "$run/ollama-local.XXXXXX.log")
  OLLAMA_NO_CLOUD=1 OLLAMA_HOST="127.0.0.1:$port" OLLAMA_NUM_PARALLEL=2 \
    OLLAMA_DEBUG=0 OLLAMA_DEBUG_LOG_REQUESTS=0 OLLAMA_NOHISTORY=1 \
    ollama serve > "$logfile" 2>&1 &
  ollama_pid=$!
  trap 'kill "$ollama_pid" 2>/dev/null || true; wait "$ollama_pid" 2>/dev/null || true' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  for index in {1..40}; do
    kill -0 "$ollama_pid" 2>/dev/null || fail "O Ollama não iniciou. Consulte o log local."
    if grep -Fq 'Ollama cloud disabled: true' "$logfile" &&
       grep -Fq "Listening on 127.0.0.1:$port " "$logfile"; then
      break
    fi
    sleep 0.25
  done
  grep -Fq 'Ollama cloud disabled: true' "$logfile" &&
    grep -Fq "Listening on 127.0.0.1:$port " "$logfile" ||
    fail "O Ollama não confirmou loopback e cloud desativada."
  p2 python - "$port" "$model" "$digest" <<'PY'
import sys
from olx_finance.agent.inference import InferenceSettings, OllamaBackend, _local_call

port, model, digest = sys.argv[1:]
try:
    if _local_call(int(port), "/api/version", None, 5)["version"] != "0.40.22":
        raise ValueError
    OllamaBackend(InferenceSettings(port=int(port), model=model, digest=digest))
except Exception:
    raise SystemExit("Versão, tag, digest ou quantização local do Ollama divergente.") from None
PY
}

evaluate() {
  local phase=$1 execution=$2 auth
  shift 2
  auth="$run/autorizacoes-$phase.csv"
  if [[ -f $auth ]]; then
    set -- "$@" --auth "$auth"
  fi
  cli "$phase" --gold "$gold" --split "$split" --config "$config" --execution "$execution" \
    --port "$port" --model "$model" --digest "$digest" "$@"
}

review_sheet() {
  local phase=$1 draft="$run/autorizacoes-$1.rascunho.csv"
  if [[ ! -e $draft ]]; then
    save "$phase-revisao" cli preparar-autorizacoes --split "$split" \
      --execution "$run/$phase.db" --auth-phase "$phase" --output "$draft"
  fi
}

case "$mode" in
  preflight)
    save preflight preflight
    ;;
  retomar)
    [[ ! -f $config ]] || fail "Configuração congelada. Use a operação da fase correspondente."
    save preflight preflight || fail "Consulte os bloqueios no agregado preflight.json."
    save reconciliacao cli reconciliar
    if ! save particao cli preparar-particao --gold "$gold" --split "$split" --labels "$labels" --groups "$groups"; then
      if [[ ! -e $groups && ! -e $labels && ! -e $split ]]; then
        p2 python - "$gold" "$groups" <<'PY'
import csv
import sys
from pathlib import Path
from evaluation.pacote2 import read_gold
from evaluation.private_run import external_path

with external_path(Path(sys.argv[2])).open("x", encoding="utf-8", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(("Id_pedido", "grupo"))
    writer.writerows((key, "") for key in sorted(read_gold(external_path(Path(sys.argv[1])))))
PY
        printf '%s\n' "Preencha os grupos revisados em $groups ou indique rótulos já agrupados."
      fi
      fail "Partição pendente. Revise particao.json e repita retomar."
    fi
    start_ollama
    [[ -f $reports/amostra.json ]] || save amostra evaluate amostra "$run/amostra.db"
    [[ -f $reports/desenvolvimento.json ]] || save desenvolvimento evaluate desenvolvimento "$run/desenvolvimento.db"
    review_sheet amostra
    review_sheet desenvolvimento
    ;;
  congelar)
    [[ -f $reports/desenvolvimento.json ]] || fail "Conclua e revise o desenvolvimento."
    start_ollama
    save congelamento-configuracao evaluate desenvolvimento "$run/desenvolvimento.db" --freeze
    ;;
  reserva)
    [[ -f $config ]] || fail "Congele a configuração após revisar o desenvolvimento."
    start_ollama
    [[ -f $reports/reserva.json ]] || save reserva evaluate reserva "$run/reserva.db"
    review_sheet reserva
    ;;
  medir)
    [[ -f $config ]] || fail "Congele a configuração antes da medição dedicada."
    start_ollama
    measurement=$(mktemp -d "$run/medicao.XXXXXX")
    save desempenho evaluate amostra "$measurement/amostra.db"
    ;;
  autorizar)
    phase=${2:-}
    case "$phase" in amostra|desenvolvimento|reserva) ;; *) fail "Indique amostra, desenvolvimento ou reserva." ;; esac
    [[ -f $run/$phase.db && -f $run/autorizacoes-$phase.csv ]] || fail "Faltam a execução da fase e o CSV revisado."
    start_ollama
    save "$phase-autorizacao-revisada" evaluate "$phase" "$run/$phase.db"
    ;;
esac
