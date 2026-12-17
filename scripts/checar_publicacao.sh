#!/usr/bin/env bash
# Checagem somente leitura antes do push: branch, árvore limpa, entregável e ausência de dados ou segredos.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
falha() { printf 'BLOQUEADO: %s\n' "$1" >&2; exit 1; }
branch=$(git branch --show-current)
[[ "$branch" == entrega-final || "$branch" == resultados-complementares ]] \
  || falha "branch diferente de entrega-final e de resultados-complementares"
[[ -z "$(git status --porcelain)" ]] || falha "árvore com alterações não commitadas"
arquivos=$(git ls-files)
proibidos=$(grep -iE '\.(csv|xlsx|xls|eml|db|sqlite3?|log|zip|gguf|safetensors|pem|key)$|(^|/)\.env' <<<"$arquivos" \
  | grep -vxE 'entrega/predicoes(-oficial\.PARCIAL)?\.csv' || true)
[[ -z "$proibidos" ]] || falha "arquivos de dados versionados: $proibidos"
grep -qxE 'entrega/predicoes(-oficial\.PARCIAL)?\.csv' <<<"$arquivos" || falha "CSV de predições ausente"
# Resultados complementares só passam com o CSV completo; o parcial sozinho não basta.
if [[ "$branch" == resultados-complementares ]]; then
  grep -qxF 'entrega/predicoes.csv' <<<"$arquivos" || falha "CSV completo entrega/predicoes.csv ausente"
fi
if git grep -nIE 'sk-or-v1-[A-Za-z0-9_-]{20,}|sk-ant-|ghp_[A-Za-z0-9]{20}|BEGIN [A-Z ]*PRIVATE KEY' -- . ':!scripts/checar_publicacao.sh' \
  | grep -v 'fullmatch\|"a" \* 30'; then falha "possível segredo versionado"; fi
for doc in docs/19_entrega_final.md docs/20_resultados_complementares.md; do
  [[ ! -e "$doc" ]] || ! grep -n 'PENDENTE' "$doc" || falha "métricas PENDENTE em $doc"
done
git log --oneline -1
printf 'Pronto para publicação: %s commits sobre origin/claude/liberacao-v13.\n' \
  "$(git rev-list --count origin/claude/liberacao-v13..HEAD)"
