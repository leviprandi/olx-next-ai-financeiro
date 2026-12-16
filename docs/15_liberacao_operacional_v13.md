# Missão v1.3 — Liberação operacional focalizada

Base: `4a6908c6427aaa62df52cf357d45520abf1bfe9f` (v1.2, preservado). Trabalho na
referência isolada `claude/liberacao-v13`, derivada dele. Nenhuma chamada ao
OpenRouter, nenhuma inferência paga, nenhum dado oficial acessado, nenhum push.

## 1. Encerramento da v1.2

- Aprovação técnica em DEV sintético; bloqueio operacional do lote pelo achado A1.
- Medidos: 34/34 ações corretas, 16 ferramentas, seis pedidos com ganho investigativo,
  30,67 pedidos/minuto (recibo `recibo-v12-real`).
- Sem benefício incremental demonstrado da investigação nas decisões finais.
- A auditoria independente seguiu duas camadas e declarou desvio de leitura; os testes
  executados pelo operador não são atribuídos ao auditor.
- Observação desta missão (M4): dois dos 34 pedidos terminaram com falha técnica
  (`ValidationError`) e escalonamento técnico que coincidiu com a ação esperada
  (`olx-v12-0-v12-refutar-segundo-fornecedor`, `olx-v12-1-conflito-vias`). O 34/34 de ações
  inclui esses dois casos; não são acertos de decisão financeira.

## 2. A1 — diagnóstico e proteção

**O processamento por blocos basta?** Não. `run(limit=N)` permitia blocos manuais, mas sem
critério objetivo de parada: toda exceção (orçamento, autenticação, 5xx, roteamento) virava
linha técnica `falha`; `KeyboardInterrupt` descartava os pedidos concluídos em voo
(`wait(pending)` sem gravar) e o cancelamento gerava escalonamento técnico. Sem mudar a fila,
a persistência nem o livro, a menor proteção determinística foi:

| Peça | Função |
|---|---|
| `agent/impediment.py` | `OperationalImpediment` (herda de `BaseException`: nenhum tratador de falha segura o absorve), `ProviderGuard` (suspensão e falhas consecutivas, thread-safe), `BatchSuspended` |
| `openrouter.py` | `ProviderFault` classifica na origem (auth, crédito, roteamento, indisponível, rejeitado, incerto); `_complete` consulta o guard antes de cada reserva e converte, sob supervisão, falhas em impedimentos; reserva e épocas de chamada |
| `execution/store.py` | `suspensao` (run_meta), tabela `holds`, `claim()` trava com suspensão ou retenção, retomada explícita com evidência |
| `execution/runner.py` | captura impedimentos, preserva concluídos, libera ou retém o pedido, triagem na retomada, `export_csv` recusa lote suspenso/retido, `export_partial` marcada |

Classificação (sem limiares arbitrários, exceto um):

- **Imediatos (suspendem na 1ª ocorrência):** saldo seguro insuficiente; HTTP 401/402/403;
  HTTP 404 (endpoint/ZDR/roteamento); modelo ou provedor divergente; BYOK; cobrança divergente
  da reserva (livro bloqueado).
- **Persistência:** 429/408/5xx/erro de conexão/4xx de rejeição. O guard conta falhas
  consecutivas sem sucesso intercalado; o limiar é **5** (> concorrência máxima 4: uma rajada
  que atinge todos os pedidos em voo uma vez não basta). Falhas de interpretação do modelo
  (JSON inválido, validação) continuam individuais e não contam.
- **Cobrança incerta** (requisição saiu e o desfecho é desconhecido, ou custo ilegível): o
  pedido fica **retido para conciliação**, nunca vira linha de CSV, a reserva permanece no
  livro e nada é reenviado. Também conta para o guard.
- **Falha sem cobrança incerta:** o pedido volta à fila com *época* nova de identificador de
  chamada (`call_id` ganha sufixo `:rN` a partir da 2ª tentativa; a 1ª mantém o hash
  histórico), até 3 tentativas; depois é retido para deliberação.
- **Interrupção do operador:** em voo concluem ou voltam à fila; resultados válidos são
  gravados; nada vira escalonamento técnico.

Retomada: `run()` recusa lote suspenso. `retomar` exige evidência textual e a registra no
histórico. Ao retomar, a triagem retém todo pedido já despachado cujo identificador tenha
reserva aberta no livro (inclusive rejeições HTTP, tratadas conservadoramente); o operador
concilia pedido a pedido (`conciliar`), o que reprocessa com época nova sem liberar a reserva.
Reservas incertas nunca são liberadas por timeout ou reinicialização, e o livro, os resultados
anteriores e a fila nunca são reinicializados.

Modo supervisionado: o contrato original de `InferenceError` permanece fora do runner (sonda,
preflight, uso direto); só o `BatchRunner` liga a supervisão.

Limitação conhecida: uma reserva de chamada rejeitada com HTTP definitivo (ex.: 401) também
fica aberta (US$ ~0,21 de pior caso cada) até conciliação manual; a reserva só é liberada por
procedimento próprio, fora desta missão.

## 3. Tenacity e PyBreaker — decisão: não adotar

- **Tenacity** automatizaria repetição de chamadas. A regra proíbe reenviar entrega ou cobrança
  incerta, e a repetição segura já existe no nível do pedido (época nova, limite de 3), com
  contabilidade no livro. Um retry por chamada reutilizaria o identificador ou duplicaria
  reservas.
- **PyBreaker** mantém estado só em memória e por processo; não persiste suspensão, não
  coordena trabalhadores com o runner e não conhece o livro. Um contador consecutivo com trava é
  ~40 linhas (`ProviderGuard`) e a suspensão persistente fica no SQLite de execução.
- Nenhuma dependência adicionada; `uv.lock` inalterado.

## 4. M3

Causa confirmada em `Investigator._native_execute`: na branch de busca documental, `before`
(assinatura verificada) era sobrescrita por um conjunto de IDs de questões, tornando
`mudou_estado_verificado` sempre verdadeiro. Corrigido renomeando a variável local (`known`).
O cálculo independente de progresso dos recibos (`detail["progresso"]`) não foi tocado.
Regressão `test_m3_...` compara o sinal enviado ao modelo com a assinatura medida de forma
independente; falha sem a correção (consulta sem progresso sinalizada como mudança) e passa com
ela, cobrindo consulta com e sem progresso real.

## 5. M4 — segunda via (somente leitura)

`evaluation/conferencia_m4.py` abriu `execucao-sintetica-v12.db` com `mode=ro&immutable=1`
(mtime inalterado), reconstruiu o fixture determinístico (snapshot idêntico ao do banco) e usou
as expectativas existentes de `sample()`. Resultado: 34 pedidos, 8 envios, **0 divergências**
de ação, protocolo, arquivo, ocorrência, via (a mais recente válida) e autorização (`permitida`
nos envios; `negada` nos negados). Segunda via: `PAG-2026-000001`, `fixa.txt`, via 2, nos dois
pedidos. Evidência: `docs/evidencias_v13/m4_conferencia_segunda_via.json`. Nenhuma inferência.

## 6. Rastreabilidade

- `evaluation/manifesto_candidato.py` emite commit, árvore limpa, hash do código, Skill,
  limites, perfil, `uv.lock` e os artefatos históricos da v1.2 (hash, Skill e snapshot
  registrados). **Contemporâneo:** hash da Skill e snapshot gravados no próprio recibo e no
  `run_meta` do banco; a Skill do commit v1.2 confere com o registrado. **Retrospectivo
  (operador):** o vínculo ao commit `4a6908c` (consistente com o horário: commit 03:54:45, banco
  03:57); o recibo da auditoria não carrega Skill.
- `execution/candidate.py` coloca `identidade_candidato` (código, limites, parâmetros de
  suspensão, Skill, snapshot) na configuração congelada. Teste com cópia do banco v1.2: a
  reabertura com a identidade v1.3 levanta `ConfigurationMismatch`. Mudar limites, Skill ou
  snapshot muda a identidade.

## 7. Teto financeiro acumulado (US$ 5 → US$ 7)

- Livro: tabela `ceiling_log` (só cresce). `reserve` usa o teto vigente (padrão US$ 5 se não
  houver registro), com a reserva de auditoria de US$ 0,50 mantida. Gastos, reservas
  (inclusive incertas), chamadas e histórico não são tocados.
- `raise_ceiling` exige evidência, valor maior que o atual e ≤ US$ 7, limite externo da chave
  de US$ 5 ou US$ 10 que comporte o novo teto, uso real que caiba, e livro não bloqueado.
- A chave de US$ 10 passa a ser aceita (`KEY_LIMITS`); o uso remoto vem de `limit - remaining`.
- CLI `evaluation/teto_financeiro.py`: `conferir` (somente leitura) e `atualizar` (confere a
  conta, depois registra).

## 8. Testes (offline, transporte simulado)

Nada abaixo demonstra disponibilidade real do provedor.

- Baseline v1.2 no worktree isolado: 697 passed. Final: ver tabela de verificação na entrega
  (suíte completa preservando as 697 expectativas, mais testes novos em
  `tests/test_v13_suspensao.py` para orçamento, indisponibilidade concorrente, autenticação,
  timeout com cobrança incerta, suspensão sem novas inferências, preservação de concluídos e
  reservas, retomada sem duplicação, interrupção concorrente e sequencial, exportação parcial
  marcada, identidade/configuração, M3, teto e execução privada).
- "83 regressões críticas": o conjunto não está definido no repositório; não foi possível
  isolá-las por nome. Foram reexecutadas todas as 697 originais sem alteração de expectativas.
  Se o auditor tiver a lista, rodar `uv run --locked pytest -q <nós>`.

## 9. Avaliação dos 200 — decisões e declarações

- Os 200 rotulados são a referência principal; 120/80 permanece como análise complementar.
- **Exposição histórica aos rótulos declarada:** não é avaliação cega nem independente.
- Reportar separadamente: por ação (precisão/recall), erros de autorização, precisão e recall
  dos envios, matriz de confusão, limitações. Nenhuma acurácia para os 7.800 sem gabarito.
- O gabarito não entra no pipeline, na configuração, no prompt nem no checkpoint: é lido só
  depois, por `evaluate_results`.

## 10. Operação (executar no ambiente PRIVADO, nunca na conta DEV)

`evaluation/lote_privado.py` recusa a conta `devprojeto`. O livro financeiro precisa ser o
mesmo da chave; mova-o (não duplique) para o estado privado antes de usá-lo, mantendo cópia
arquivada somente leitura da conta DEV. Um livro novo na mesma chave nunca subconta (o piso
nasce do uso remoto), mas perderia o registro de reservas incertas.

```bash
# 1. preparar (conta privada)
COMMIT=<commit final>
git -C /Users/devprojeto/Projetos/OLX_Case_NextIA_Financeiro bundle create /Users/Shared/olx-v13.bundle claude/liberacao-v13
git clone /Users/Shared/olx-v13.bundle ~/olx-v13 && cd ~/olx-v13 && git checkout "$COMMIT"
uv sync --locked && uv run --locked pytest -q && uv run --locked ruff check . && uv run --locked ruff format --check .
PYTHONPATH=src:. uv run --locked python -m evaluation.manifesto_candidato --base 4a6908c6427aaa62df52cf357d45520abf1bfe9f --estado <estado-dev-copiado>

# 2. teto
PYTHONPATH=src:. uv run --locked python -m evaluation.teto_financeiro conferir --livro $LIVRO
PYTHONPATH=src:. uv run --locked python -m evaluation.teto_financeiro atualizar --livro $LIVRO --para 7 --evidencia "chave limite 10, saldo 9,99 conferidos em <data>" --privacidade-confirmada 3<$CRED
PYTHONPATH=src:. uv run --locked python -m evaluation.teto_financeiro conferir --livro $LIVRO

# 3. avaliar os 200
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado avaliar-200 --root $ROOT --db $SNAPSHOT --gold $GOLD --split $SPLIT --execucao $PRIV/exec-200.db --saida $PRIV/saida --livro $LIVRO --privacidade-confirmada 3<$CRED

# 4. 7.800 (somente após conferir a avaliação)
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado oficial --root $ROOT --db $SNAPSHOT --gold $GOLD --execucao $PRIV/exec-7800.db --saida $PRIV/saida --livro $LIVRO --privacidade-confirmada --avaliacao-conferida 3<$CRED

# 5. validar o CSV
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado validar --root $ROOT --db $SNAPSHOT --gold $GOLD --execucao $PRIV/exec-7800.db --saida $PRIV/saida --csv $PRIV/saida/predicoes-oficial.csv
```

(`3<$CRED` entrega a chave pelo descritor 3: arquivo 600, dono do usuário, um link.)

**Monitoramento.** Em outro terminal: `python -m evaluation.operacao_lote estado $PRIV/exec-7800.db`
(contagens, suspensão, retenções) e `teto_financeiro conferir`. Interromper: Ctrl-C uma vez e
aguardar o encerramento dos trabalhadores em voo.

**Suspensão.** O processo sai com código 3 e grava `predicoes-*.PARCIAL.csv` (+ manifesto
`INCOMPLETO_NAO_E_LOTE_FINAL`). O CSV final só existe se o lote estiver completo.

**Retomada.** (a) corrigir a causa (credencial, saldo/teto, roteamento); (b) `operacao_lote
retomar $DB --evidencia "<o que foi resolvido>"`; (c) reexecutar o mesmo comando do lote;
(d) para pedidos retidos: conferir cobrança na conta e `operacao_lote conciliar $DB --pedido ID
--resolucao "<conferência>"`; reexecutar. A retomada recusa configuração, código, Skill ou
snapshot diferentes.

**Qualidade, segurança, custo, vazão (avaliar-200).** No JSON: `avaliacao_200` (matriz,
precisão/recall por ação, `envios_autorizacao_negada` deve ser 0, envios incorretos pelo
gabarito), `contabilidade` (custo × teto), `desempenho` (p50/p95, `pedidos_s_nesta_invocacao`;
projetar 7.800 por esse ritmo), `fila` sem `falha` inesperada, `retencoes_abertas` vazia. A
decisão de liberar os 7.800 é do operador.

**Limitações.** `lote_privado.py` foi exercitado só com fixtures sintéticas e transporte
simulado; o formato real dos arquivos oficiais depende de `scan_requests`/`read_gold` (herdados
e testados nos pacotes anteriores), e a fase `oficial` entrega o CSV dos 7.800 (a composição com
as 200 previsões, se o formato final exigir 8.000 linhas, é decisão do operador). O desempenho
real do provedor, a vazão e o custo só se conhecem na execução autenticada.
