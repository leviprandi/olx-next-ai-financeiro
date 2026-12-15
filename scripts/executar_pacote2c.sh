#!/bin/bash
set -euo pipefail
umask 077

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $(id -un) != devprojeto ]] || fail "A retomada com dados do case é exclusiva da conta pessoal."
code=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$code"
mode=${1:-retomar}
case "$mode" in
  conferir|particao|snapshot|preflight|bloqueio|retomar|amostra|desenvolvimento|congelar|reserva|medir|autorizar|projetar) ;;
  *) fail "Use conferir, particao, snapshot, preflight, bloqueio, amostra, desenvolvimento, autorizar, congelar, reserva, medir ou projetar." ;;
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
run="$previous/pi04-evidencias"
case "$run/" in "$base/"*) fail "A execução deve ficar fora dos originais." ;; esac
[[ ! -L $run ]] || fail "O diretório de execução deve ser local e direto."
mkdir -p "$run/relatorios-revisar"
chmod 700 "$run" "$run/relatorios-revisar"
reports="$run/relatorios-revisar"
old_db=${OLX_OLD_DB:-"$previous/financeiro-p2.db"}
db=${OLX_DB:-"$previous/financeiro-pi04-evidencias.db"}
gold=${OLX_GOLD:-"$base/treino/respostas_treino.csv"}
split=${OLX_SPLIT:-"$run/split"}
if [[ -z ${OLX_SPLIT:-} ]]; then
  if [[ -f $previous/split/concluido.json ]]; then
    split="$previous/split"
  elif [[ -f $previous/pacote2b/split/concluido.json ]]; then
    split="$previous/pacote2b/split"
  fi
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

# A retomada exige uma medição válida: casos presentes, versões e snapshot iguais aos atuais
# e ausência de bloqueio sistêmico. Medição ausente, inconclusiva ou bloqueante interrompe.
check_blockage() {
  [[ -n ${OLX_CASES:-} && -f $OLX_CASES ]] || fail "Informe OLX_CASES (casos de desenvolvimento): sem medição não há retomada."
  p2 python -m evaluation.finance_data verificar-medicao --db "$db" --split "$split" \
    --desenvolvimento-completo --cases "$OLX_CASES" --report "$reports/bloqueio-generalizado.json" >/dev/null ||
    fail "Medição ausente, inconclusiva, bloqueante ou não vinculada aos casos, à partição e ao snapshot atuais."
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
  check_blockage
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

check_reviewed_phase() {
  local phase=$1
  [[ -f $reports/$phase-autorizacao-revisada.json ]] ||
    fail "Conclua a revisão independente da autorização de $phase com autorizar."
  p2 python - "$reports/$phase-autorizacao-revisada.json" "$run/$phase.db" \
    "$run/autorizacoes-$phase.csv" <<'PY'
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

report, checkpoint, auth = map(Path, sys.argv[1:])
with report.open() as handle:
    checked = json.load(handle)
with closing(sqlite3.connect(checkpoint.as_uri() + "?mode=ro", uri=True)) as db:
    current = db.execute("SELECT value FROM run_meta WHERE key='config'").fetchone()
if (
    current != (checked["configuracao_execucao"],)
    or hashlib.sha256(auth.read_bytes()).hexdigest() != checked["sha256_autorizacoes"]
):
    raise SystemExit("Revisão de autorização divergente do checkpoint ou do CSV atual.")
envios = checked["avaliacao"]["envios"]
if envios["envios"] != envios["envios_autorizacao_permitida"]:
    raise SystemExit("Envio sem autorização independente confirmada. Interrompa.")
PY
}

case "$mode" in
  conferir)
    # 1. Kit, ambiente e hashes: o SHA-256 do tar já foi conferido na extração.
    p2 python - <<'PY'
import sqlite3
import sys

from olx_finance.data.store import INGESTION_VERSION, SCHEMA_VERSION
from olx_finance.data.retrieval import QUERY_VERSION
from evaluation.pacote2 import INPUT_REVISION

if (INGESTION_VERSION, SCHEMA_VERSION, QUERY_VERSION, INPUT_REVISION) != ("6", 4, "5.0", "pi04-evidencias"):
    raise SystemExit("Versões do kit divergentes da intervenção PI-04.")
print(f"sqlite {sqlite3.sqlite_version}; python {sys.version.split()[0]}; versões PI-04 conferidas")
PY
    p2 pytest -q
    ;;
  particao)
    # 2. A partição congelada (194 grupos, 120/80) é só verificada, nunca recriada.
    [[ -f $split/concluido.json ]] || fail "Partição congelada ausente: não recrie. Localize a original."
    save particao cli preparar-particao --gold "$gold" --split "$split" --labels "$labels" --groups "$groups"
    ;;
  snapshot)
    # 3 e 4. Uma única reconstrução, em novo arquivo; o snapshot anterior é preservado.
    [[ ! -e $db ]] || fail "O novo snapshot já existe. Verifique-o com preflight; não reconstrua."
    [[ -f $old_db ]] || fail "Snapshot anterior ausente em $old_db."
    case "$(cd "$(dirname "$db")" && pwd -P)/$(basename "$db")" in
      "$(cd "$(dirname "$old_db")" && pwd -P)/$(basename "$old_db")") fail "Destino igual ao snapshot anterior." ;;
    esac
    ingest=(python -m evaluation.finance_data ingerir --root "$base" --db "$db")
    if [[ -n ${OLX_ENCODINGS:-} ]]; then ingest+=(--encodings "$OLX_ENCODINGS"); fi
    save ingestao p2 "${ingest[@]}"
    ;;
  preflight)
    save preflight preflight
    save reconciliacao cli reconciliar
    ;;
  bloqueio)
    # 5 a 7. Antes/depois e impedimentos efetivos após o verificador. Os casos são
    # obrigatórios e só podem ser da partição de desenvolvimento: sem eles não há medição.
    [[ -n ${OLX_CASES:-} && -f $OLX_CASES ]] || fail "Informe OLX_CASES (casos de desenvolvimento): sem medição não há resultado."
    p2 python -m evaluation.finance_data diagnosticar --db "$db" > "$run/diagnostico-novo.json"
    if [[ -n ${OLX_OLD_DIAGNOSTIC:-} ]]; then
      save comparacao-antes-depois p2 python -m evaluation.finance_data comparar-snapshots \
        --db "$db" --before "$OLX_OLD_DIAGNOSTIC"
    fi
    save bloqueio-generalizado p2 python -m evaluation.finance_data medir-lacunas \
      --db "$db" --split "$split" --desenvolvimento-completo --cases "$OLX_CASES"
    check_blockage
    ;;
  projetar)
    # Usa a medição integrada existente, sem executar os 7.800.
    measured="$reports/desempenho.json"
    if [[ ! -f $measured ]]; then measured="$reports/desenvolvimento.json"; fi
    if [[ ! -f $measured ]]; then measured="$reports/amostra.json"; fi
    [[ -f $measured ]] || fail "Sem medição integrada para projetar."
    p2 python - "$measured" "$reports/projecao-oficial.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as handle:
    report = json.load(handle)["desempenho"]
rate = report.get("pedidos_s_nesta_invocacao")
if not rate:
    raise SystemExit("Vazão de execução indisponível. Não há projeção verificável.")
total = 7800
hours = total / rate / 3600
projection = {
    "pedidos_oficiais": total,
    "pedidos_s_medidos": rate,
    "pedidos_medidos": report.get("processados_nesta_invocacao"),
    "horas_estimadas_serial": hours,
    "horas_com_margem_de_20_pct_e_uma_hora_de_validacao": hours * 1.2 + 1,
    "p95_s_pipeline": report.get("p95_s_pipeline"),
    "natureza": "estimativa_linear_a_partir_da_medicao_dedicada",
}
json.dump(projection, open(sys.argv[2], "w"), indent=2)
print(json.dumps(projection))
PY
    ;;
  retomar|amostra)
    check_blockage
    [[ ! -f $config ]] || fail "Configuração congelada. Use a operação da fase correspondente."
    save preflight preflight || fail "Consulte os bloqueios no agregado preflight.json."
    save reconciliacao cli reconciliar
    [[ -f $split/concluido.json ]] || fail "Partição congelada ausente."
    save particao cli preparar-particao --gold "$gold" --split "$split" --labels "$labels" --groups "$groups"
    start_ollama
    [[ -f $reports/amostra.json ]] || save amostra evaluate amostra "$run/amostra.db"
    review_sheet amostra
    ;;
  desenvolvimento)
    check_reviewed_phase amostra
    [[ ! -f $config ]] || fail "Configuração já congelada."
    start_ollama
    [[ -f $reports/desenvolvimento.json ]] || save desenvolvimento evaluate desenvolvimento "$run/desenvolvimento.db"
    review_sheet desenvolvimento
    ;;
  congelar)
    [[ -f $reports/desenvolvimento.json ]] || fail "Conclua e revise o desenvolvimento."
    check_reviewed_phase desenvolvimento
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
