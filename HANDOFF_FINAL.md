# HANDOFF FINAL — identificação de pagamentos (bb3c29b → candidato)

Estado salvo em 16/12/2026 às 09h33 (-03). Nada foi commitado, publicado ou enviado: o `git` não funciona
no sandbox desta sessão. Nenhuma chamada externa foi feita. Toda medição foi offline, com as interpretações já
gravadas em `exec-200-bb3c29b.db`. Os 200 rotulados já foram expostos no desenvolvimento, então esta
não é uma avaliação cega.

Base dos caminhos: `S=/Users/leviprandi/.local/state/olx-execucao-final`, `D=$S/diagnostico-claude`.

## 1. Estado do código (worktree `/Users/leviprandi/olx-final-bb3c29b`, sem commit)

Diff completo: `$D/estado-final-0930/alteracoes.diff`. Originais em `$D/estado-final-0930/originais/`.
Cópia integral do código: `$D/estado-final-0930/codigo/`.

| Arquivo | Alteração | Estado |
|---|---|---|
| `src/olx_finance/data/parsers.py` | Aliases do relatório da Tesouraria: `id`, `valor r`, `cnpj cpf`, `c custo`, `meio de pagamento`, `dados bancarios`, `destino` | concluída |
| `src/olx_finance/data/workbook.py` | Serial inteiro do Excel em coluna de data sem formato de data; coluna "Emissão" vira via só se **todas** as células forem rótulos de via e não houver outra coluna de via | concluída |
| `src/olx_finance/data/normalize.py` | Resíduo de float do XLSX (<1e-6) arredondado para centavos; `repaired_tax_id` (só espaço interno e letra O→0, sem inferir dígito); `ambiguous_readings` (dd/mm × mm/dd) | concluída |
| `src/olx_finance/data/store.py` | Aplica o CNPJ tipográfico na ingestão; `INGESTION_VERSION` "8"→"9" | concluída |
| `src/olx_finance/data/documentary.py` | Vazão: índice invertido em `collect` + interseção de tokens; recuperação de 2,11→0,58 s/pedido | concluída; **equivalência não conferida** (ver 5) |
| `src/olx_finance/data/directory.py` | `file_name` em NFC (o CSV saía em NFD e o avaliador compara por igualdade) | concluída |
| `src/olx_finance/policy/verifier.py` | (a) data ambígua refuta só se nenhuma leitura cabe; (b) corroboração; (c) lacuna de origem refutada por campo íntegro | (a) concluída; (b)/(c) **parciais**, ver 4 |
| `tests/test_pacote2c.py` | Versão de ingestão esperada "9" | concluída |
| `tests/test_parsers_tesouraria.py` | 8 testes novos de parser (sintéticos) | concluída |

Autorização (regras 1/2, `policy/authorization.py`) e `decision.py` **não foram alterados**.

## 2. Snapshots e caches

| Artefato | Caminho | Observação |
|---|---|---|
| Snapshot oficial original (ingestão 8) | `$S/financeiro-oficial.sqlite3` | intocado |
| Snapshot v3 (só parser, ingestão 8) | `$D/financeiro-v3.sqlite3` (somente leitura) | sha256 `57e98f6a1b224998f7e35a3dabf8ef6a77160f796af8f2527b403dcdc78e3257`; lido só pelo código preservado em `$D/intermediario-60pct/codigo` |
| **Snapshot v4 (atual, ingestão 9)** | `$D/financeiro-v4.sqlite3` (somente leitura) | hash em `$D/estado-final-0930/snapshot-v4.sha256`; **é o que o código atual lê** |
| Cache de recuperação v4 (código antigo do documental) | `$D/estado-final-0930/replay/cache-v4.json` | base de todas as medições do verificador |
| Cache v4b (código otimizado) | `$D/estado-final-0930/replay/cache-v4b.json` | gerado, ainda **não comparado** com o v4 |
| Versão intermediária de 60% | `$D/intermediario-60pct/` | código, replays e scripts |
| Registro de intervenções | `$D/registro-intervencoes.md` | métricas da tabela 3 |

## 3. Últimas métricas medidas (197 rotulados com checkpoint)

| # | Estado | Acerto | Envios | Errados* |
|---|---|---|---|---|
| 0 | bb3c29b (replay sem LLM = execução real) | 76 (38,6%) | 2 | 0 |
| 1 | + parser (snapshot v3) — **intermediário preservado** | 120 (60,9%) | 45 | 0 |
| 2 | + CNPJ tipográfico (v4) | 120 (60,9%) | 45 | 0 |
| 3 | + data ambígua | 121 (61,4%) | 46 | 0 |
| 4–6 | + corroboração + origem refutada + NFC (versões intermediárias) | 161 (81,7%) | 63 | 0 |
| **atual** | regras restritas aos invariantes (cópias divergentes, `extracao_divergente`, vínculo de 2 campos) | **158 (80,2%)** | **60** | **0** |

\*Errados = protocolo, arquivo ou autorização independente (regras 1/2 relidas de `centros_de_custo.xlsx`).
Na última medição: 0 protocolo errado, 0 arquivo divergente e 0 autorização negada.

Vazão (execução real bb3c29b): 200 em 712 s com 4 threads. A investigação com LLM rodou em 134 pedidos,
consumiu 2.466 de 2.785 s e **mudou a ação em 0 pedidos**. A interpretação tem p50 de 3,1 s.

## 4. Pendência crítica de decisão (bloqueia o congelamento)

`tests/p1b/test_policy.py::test_rival_with_genuinely_unknown_amount_stays_plausible` **falha**.
O motivo é a regra de corroboração (`_corroborated` + `_merely_unknown` em `verifier.py`): ela descarta um
rival sem valor legível quando outro candidato confirma todas as pistas. Isso contraria um invariante da
arquitetura v1.2 e é uma decisão de política, não um bug. Opções:

- **Aceitar** (decisão da coordenação): atualizar o teste para o novo invariante, que é "rival apenas desconhecido,
  sem contradição nem conflito, não impede envio do único corroborado". Ganho medido: cerca de +15 envios corretos.
- **Rejeitar**: no bloco `if corroborated:` de `verify`, manter `plausible` inalterado (sem filtrar os abertos)
  e preservar só o ramo `uncorroborated` (0 corroborados → escala). Esse ramo nunca envia.
  Depois, remedir com `fast.py`. Espera-se perto de 70%, mas não foi medido.

## 5. Testes

- Executado por último: `764 passed, 1 failed, 1 skipped`. A falha é a da seção 4. `ruff check` e `ruff format --check` passaram antes da última edição; **rodar de novo**.
- Pendentes:
  1. Equivalência do documental otimizado: comparar `cache-v4.json` com `cache-v4b.json`, ignorando `duration_ms`.
  2. Replay ponta a ponta com o código final (`replay.py` no snapshot v4).
  3. Testes unitários das regras novas do verificador (data ambígua, corroboração, origem refutada).
  4. Rodar o lote real com o LLM.

## 6. Comandos exatos

```bash
cd /Users/leviprandi/olx-final-bb3c29b
uv run --locked pytest -q
uv run --locked ruff check . && uv run --locked ruff format --check .
S=/Users/leviprandi/.local/state/olx-execucao-final; D=$S/diagnostico-claude; R=$D/estado-final-0930/replay
# avaliação rápida (verificador+decisão sobre recuperação em cache, ~10 s, sem LLM)
PYTHONPATH=src:. uv run --locked python $R/fast.py $D/financeiro-v4.sqlite3 $R/cache-v4.json /tmp/fast.json
# replay ponta a ponta sem LLM (interpretações gravadas; ~3-8 min)
PYTHONPATH=src:. uv run --locked python $R/replay.py $D/financeiro-v4.sqlite3 $S/exec-200-bb3c29b.db /tmp/replay.json
# reconstruir snapshot (~50 s)
PYTHONPATH=src:. uv run --locked python -m evaluation.finance_data ingerir --root /Users/leviprandi/Projetos/OLX_Case_NextIA_Financeiro/Data/base_candidato --db $D/financeiro-v5.sqlite3
```

Lote real: é o mesmo CLI usado no bb3c29b (`evaluation/lote_privado.py`), com o candidato **executado pelo
candidato humano**. A chave entra pelo descritor 3 (arquivo 600), e Claude não a manuseia. Usar `--db $D/financeiro-v4.sqlite3`,
um `--execucao` NOVO (ex.: `$S/exec-200-cand.db`; o fingerprint de configuração muda) e um `--saida` novo.
Rodar primeiro `avaliar-200`, conferir e só então `oficial` com `--avaliacao-conferida`.

## 7. Próximas ações para os 7.800 até as 14h

1. Decidir a seção 4 (5 min). Depois ajustar o teste ou o código e rodar `pytest` + `ruff`.
2. Conferir a equivalência `cache-v4` × `cache-v4b` (item 5.1). Se divergir, reverter só `documentary.py` a partir de `originais/documentary.py`.
3. **Vazão:** com a investigação, 7.800 levariam cerca de 7,7 h, o que não cabe. A investigação mudou 0 ações em 200.
   Precisa de aprovação da coordenação, porque é arquitetura: um parâmetro opcional em `sqlite_pipeline`/`AgentPipeline`
   que pule `investigator.run` (`pipeline.py`, bloco `if not is_grounded(...) and has_useful_operation(...)`).
   Estimativa sem investigação, com 4 threads: interpretação ~3,4 s + recuperação ~0,6 s, o que dá cerca de 1 pedido/s, ou ~2–2,5 h.
   O runner limita a 4 workers (`execution/runner.py`, linha 51).
4. Congelar: copiar a worktree e registrar os sha256 de snapshot e código. Rodar `avaliar-200` real e comparar com 80,2%.
   Em seguida, `oficial` (7.800) e `validar` do CSV.
