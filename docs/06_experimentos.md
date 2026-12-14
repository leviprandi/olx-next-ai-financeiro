# Pacote 0 — Engenharia, benchmark e execução privada

## Ambiente e escopo verificados

Em 14/12/2026, na conta `devprojeto` e no repositório OLX autorizado, o
histórico acessível continha o commit inicial vazio `869a85d`. A área de código
listava os cinco documentos fornecidos e metadados do Git/macOS. A inspeção de
nomes, tipos e histórico inicial encontrou apenas arquivos previstos e nenhum
link simbólico na árvore de código. As verificações de separação entre contas
continuam as relatadas pelo candidato em D32.

Fontes presentes: Missão do Pacote 0, plano vigente, regras v1.0, arquitetura
v1.2 e registro de IA. Faltam na DEV as cópias revisadas de
`politica_atendimento.md`, `dicionario_layouts.md` e do README oficial da base.
Os contratos usam 03 v1.0/05 v1.2. A leitura literal dos formatos e sua
confrontação com os parsers dependem do material autorizado.

Ollama cliente e servidor 0.40.22 e Apple Git 2.50.1 reutilizados. Python
convencional 3.14.11 e uv 0.13.15 foram preparados na pasta ignorada
`.tooling/`. A resolução e instalação do lockfile funcionaram em arm64, com
Ruff 0.17.7, pytest 9.2.0, Pydantic 2.14.4, lxml 6.2.1, openpyxl 3.1.5,
defusedxml 0.7.1 e RapidFuzz 3.14.7. Em DEV, o uv incluiu o atalho
`~/.local/bin/python3.14` para seu Python gerenciado e o Ollama gerou seu par
de chaves local padrão na primeira inicialização. Pesos, ambiente virtual e
telemetria descartável ficam fora do Git. As execuções foram sintéticas, com
servidor em loopback, `OLLAMA_NO_CLOUD=1`, confirmação de digest e quantização
e sem uso de login. O download de pesos públicos foi a operação de rede de
modelos. Seguem as verificações de isolamento e privacidade dos gates posteriores.

## Contratos e responsabilidades

| Arquivo em `src/olx_finance/contracts/` | Fronteira e escopo |
| --- | --- |
| `request.py`, `interpretation.py` | Contexto de identidade e referência temporal confiáveis. Interpretação exige evidência literal, com precisão, negação/correção, ambiguidade e ausência. |
| `retrieval.py` | Codex/1A. Ocorrências físicas, centavos inteiros assinados, agrupamento por protocolo verificável, registro de qualidade e defeitos, cobertura tipada e snapshot. `PaymentRetrieval.retrieve(request, interpretation)` executa o plano obrigatório. |
| `verification.py` | Claude Code/1B. `IdentificationVerifier.verify(request, interpretation, retrieval)` declara um dos cinco estados IDP-06 e devolve conjunto plausível, delimitação comprovada, via quando determinada, centro R1 com origem e evidências, lacunas e conflitos. |
| `tools.py` | 1A oferece as quatro operações de leitura em `FinancialTools`; 1B controla o escopo, os indícios, as hipóteses e as referências antes de executá-las. `InternalToolResult` guarda evidência restrita e `LLMToolView` contém somente resumos autorizados do mesmo pedido e snapshot, até 20. Ausência de resumo é inconclusiva. |
| `policy.py` | Claude Code/1B. Autorização por candidato no escopo do pedido/snapshot. Decisão interna com motivo e referências já permitidas. `PredictionRow` valida a estrutura de PRI-03/04/R2, formato da lista, um arquivo para protocolo inequívoco, rascunho e segurança das células. |

O verificador deve verificar o plano obrigatório, a qualidade do snapshot
e a delimitação semântica. `verify_against` valida integridade referencial de
candidatos, ocorrências e defeitos. Motivos investigáveis fechados são hipóteses
de fornecedor distinguíveis, indícios estruturados concorrentes, divergência
entre ocorrências e lacuna relevante com escopo pesquisável. Cada motivo vem
com referência à evidência. O roteador recebe apenas oportunidades permitidas,
potencialmente úteis, e orçamento. A decisão fundamentada, a falta de progresso
útil e o orçamento esgotado encerram a investigação. O modelo recebe apenas
o catálogo de argumentos e a visão minimizada. A política de autorização,
a resolução R1, a seleção da via, os templates, a proveniência das referências
emitidas, a ordem dos protocolos e os 7.800 IDs são implementados e testados
nos pacotes responsáveis. O Codex mantém contratos, dependências, configuração
e integração.

## Reproduzir em DEV

A partir da raiz do repositório, o uv local e seu cache podem ser usados
também nas worktrees desta conta. Quando executar a partir de uma worktree,
atribua a `repo_dev` o caminho da raiz original.

```sh
repo_dev=/Users/devprojeto/Projetos/OLX_Case_NextIA_Financeiro
export UV_CACHE_DIR="$repo_dev/.tooling/uv-cache"
export UV_PYTHON_INSTALL_DIR="$repo_dev/.tooling/python"
"$repo_dev/.tooling/bin/uv" sync --locked --offline
"$repo_dev/.tooling/bin/uv" run --locked --offline pytest -q
"$repo_dev/.tooling/bin/uv" run --locked --offline ruff check .
"$repo_dev/.tooling/bin/uv" run --locked --offline ruff format --check .
```

Com o Ollama da conta DEV, inicie uma instância em porta livre, usando o
repositório de modelos já preparado. Confirme no terminal do servidor
`Ollama cloud disabled: true` e o endereço em loopback antes dos testes.
Para repetir as execuções de concorrência 2, inicie o servidor com a
configuração abaixo. Use o mesmo contexto e limite de geração ao comparar
candidatos. Fixe o perfil e a tag antes de abrir a confirmação.

```sh
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11437 OLLAMA_NUM_PARALLEL=2 \
  OLLAMA_MODELS="$repo_dev/.tooling/ollama-models" ollama serve
```

```sh
digest_9b=56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90
PYTHONPATH=src .venv/bin/python -m evaluation.benchmark --port 11437 \
  --model qwen3.5:9b-q4_K_M --digest "$digest_9b" --suite triagem \
  --profile exemplos --context 2048 --predict 384 --concurrency 2
PYTHONPATH=src .venv/bin/python -m evaluation.tool_probe --port 11437 \
  --model qwen3.5:9b-q4_K_M --digest "$digest_9b" --context 4096 --predict 256
```

A triagem revisada tem 30 textos sintéticos distintos. A confirmação tem 60
textos distintos e separados da triagem, com classes análogas e léxico
diferente. Ela reusa a família de casos sintéticos, portanto não demonstra
generalização a pedidos reais. As métricas usam como denominador todos os
pedidos tentados. A nota semântica exige os campos, literais, precisão e estados
esperados. O código usa apenas resultados agregados e separa o aquecimento.

### Catálogo de defeitos para os pacotes seguintes

Os contratos e testes do Pacote 0 usam ocorrências sintéticas, inclusive
centavos negativos, centro originalmente vazio, cobertura interrompida,
propostas inválidas, autorização fora do escopo e CSV injetável. Para 1A/1B, os
casos ratificados em D27 incluem XML com bloco válido e trecho de escopo
indeterminado, linha TXT deslocada e largura fixa com sinal, célula XLSX com
fórmula e alias, centro explícito inválido, conflito entre vias, identidade
ambígua e permissões mistas. Construir as fixtures de parser a partir dos
layouts revisados, sem copiar registros reais. O Pacote 0 valida o tipo
monetário assinado. A regressão de parsing da representação em largura fixa
pertence a 1A.

## Execução privada pelo candidato

Após revisão, prepare uma cópia local do código versionado em diretório
privado na conta pessoal pelo procedimento manual de transferência já aceito
pelo candidato. Transfira somente código e documentação revisados, por exemplo
um arquivo de `git archive HEAD` criado na DEV e movido manualmente pelo
candidato. Exclua da transferência a pasta `.tooling/`, o clone com histórico,
a base e os artefatos de execução. Prepare uv e o Python fixado nessa conta
com `uv sync --locked`. Separe a árvore de código das pastas privadas de
entrada, execução e saída. Mantenha a sessão pessoal fora do acesso dos agentes.
Use a instalação pessoal do Ollama com o modelo local verificado, loopback e
cloud desativada. Confirme no terminal do servidor e use seu digest real.
Execute download de dependências ou pesos públicos antes de acessar os
pedidos. O código privado recusa execução na conta DEV.

A entrada de congelamento é um CSV privado em UTF-8 com cabeçalho
`Id_pedido,acao,grupo,texto`. Monte esse recorte de exatamente 200 rótulos
na conta pessoal, a partir dos originais revisados, com `acao` em
`enviar`, `pedir_informacao` ou `escalar`. Atribua o mesmo `grupo` a
pedidos correlatos, inclusive paráfrases ou referências ligadas ao mesmo
pedido. O script une também textos iguais após normalização, preserva
componentes transitivos e busca aproximação estratificada 120/80. Registra a
versão, semente e SHA-256 da entrada somente no manifesto privado. A reserva
foi examinada na auditoria anterior e continua sendo avaliação interna
com exposição histórica. Calibre somente na partição de desenvolvimento.
O split é exclusivo por diretório, com marcador de conclusão criado após os
dois artefatos. Se houver falha parcial, revise em privado e use destino novo.

Substitua os caminhos abaixo pelos caminhos privados locais e a tag e o
digest pelos do modelo escolhido. Rode o segundo comando somente após
congelamento e escolha do modelo. A amostra de desenvolvimento é de até 20
pedidos. O runner usa somente o arquivo de amostra, sem ler a reserva.
Métricas semânticas privadas requerem `--gold "$gold_privado"` com um objeto
JSON indexado pelos IDs **da amostra**, usando o schema de
`InterpretedRequest` e as evidências do pedido. Sem essas anotações, saem
validade estrutural/literal, latência e distribuição das ações de origem.
Rótulo da ação, por si só, não serve como gabarito de interpretação.

```sh
rotulos_privados=/caminho/privado/rotulos-agrupados.csv
split_privado=/caminho/privado/runtime/split-p0
eventos_privados=/caminho/privado/runtime/eventos-p0.csv
PYTHONPATH=src uv run --locked --offline python -m evaluation.private_run congelar \
  --labels "$rotulos_privados" --output "$split_privado"
PYTHONPATH=src uv run --locked --offline python -m evaluation.private_run benchmark \
  --split "$split_privado" --port 11437 --model "$modelo_local" --digest "$digest_local" \
  --profile exemplos --context 2048 --predict 384
PYTHONPATH=src uv run --locked --offline python -m evaluation.private_run diagnostico \
  --events "$eventos_privados"
```

O diagnóstico recebe CSV privado com cabeçalho `acao,defeito,excecao,tempo_ms`
e agrega as classes permitidas. Classes desconhecidas viram categorias
genéricas; nenhum valor bruto ou traceback entra no relatório. O diagnóstico
recebe eventos de execução já produzidos privadamente. Antes de compartilhar
a saída agregada, revise-a. Manifesto de IDs, amostra, anotações, eventos e
tudo que contiver detalhes ficam na conta pessoal, fora do Git.

## Resultados medidos

Mac16,8 com Apple M4 Pro, CPU de 14 núcleos, 24 GiB de RAM, Metal e 17,8 GiB
disponíveis ao runtime. Ollama 0.40.22. Pesos Q4_K_M verificados localmente:

- `qwen3.5:9b-q4_K_M` — `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90`.
- `qwen3.5:4b-q4_K_M` — `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04`.
- S5 Nano Q4_K_M pendente de identificador público verificável ou tag local
  com digest. A confirmação foi executada com o melhor resultado semântico
  disponível na triagem.

Perfil `exemplos` p0-3 e fixture p0-2, contexto 2.048, até 384 tokens de
saída, thinking desativado, temperatura 0, seed 42, timeout 120 s e
concorrência 2.

| Modelo e conjunto | Válidos com evidência | Acerto integral | Falhas de interpretação | Lote medido | Média / p50 / p95 por pedido | Pedidos/s | Memória Ollama / VRAM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen 9B, triagem | 29/30 | 16/30 | 1 | 39,66 s | 2,33 / 1,89 / 3,97 s | 0,756 | 4,49 / 4,49 GiB |
| Qwen 4B, triagem | 23/30 | 12/30 | 7 | 23,81 s | 1,43 / 1,40 / 2,44 s | 1,260 | 2,98 / 2,98 GiB |
| Qwen 9B, confirmação | 55/60 | 32/60 | 5 | 76,29 s | 2,25 / 2,30 / 4,02 s | 0,786 | 4,49 / 4,49 GiB |

| Modelo e conjunto | Intenção | Menções | Precisão | Estados | Ausências | Ambiguidade | Tokens entrada / saída | Aquecimento total / carga |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen 9B, triagem | 29/30 | 23/30 | 20/30 | 19/30 | 23/30 | 27/30 | 10.549 / 1.173 | 2,17 / 1,04 s |
| Qwen 4B, triagem | 20/30 | 17/30 | 14/30 | 15/30 | 20/30 | 21/30 | 10.549 / 1.088 | 1,49 / 0,78 s |
| Qwen 9B, confirmação | 54/60 | 45/60 | 39/60 | 38/60 | 45/60 | 54/60 | 21.156 / 2.340 | 3,22 / 2,05 s |

A pontuação de menção exige os literais esperados de forma estrita. Precisão
e estado carregam a exigência de acerto da menção correspondente. O formato
compacto deriva ausências da lista validada. O acerto integral exige todos
os critérios. Os acertos do 9B orientaram a escolha para confirmação
experimental. O 4B teve maior vazão, mais falhas e menos acertos integrais.

A primeira inferência fria em DEV levou 6,41 s e falhou na validação. O
primeiro processo de triagem encerrou na consulta de telemetria após
interrupção do servidor. O runner passou a gravar agregados parciais e a
preservar a telemetria do modelo também em caso de falha estrutural. No
reteste, o perfil completo p0-1 fez 30 tentativas em 214,14 s, com 0/30
válidas, p50 de 6,33 s, p95 de 14,03 s e 0,140 pedido/s. As primeiras
três tentativas aquecidas ocorreram em 23,19 s. O formato compacto p0-2,
com contexto 2.048, passou a 17/30 válidas a 0,575 pedido/s em série e
0,619 com concorrência 2. Essa rodada inicial repetia o texto sem indícios
três vezes e trocava valor/CNPJ no oráculo semântico. Suas medidas de
latência e estrutura são preliminares. A comparação semântica da tabela
usa a fixture corrigida e os prompts congelados de cada rodada.

Sonda de ferramentas do 9B: 5/6 comportamentos esperados. Quatro argumentos
válidos executados no mock, uma abstenção esperada e uma proposta inválida
rejeitada. Total 16,56 s, média 2,76 s, p50 2,58 s, p95 4,51 s.
Tokens de entrada/saída 5.145/192. Sonda sequencial, thinking desativado,
contexto 4.096 e saída até 256 tokens, com carga máxima reportada de 1,09 s.
A sonda mede chamadas sintéticas. Fluxo integrado e autorização independente
serão verificados nos pacotes responsáveis.

Evidência agregada retida em `.tooling/`: `triagem-qwen-9b.jsonl`,
`triagem-qwen-9b-compacto.jsonl`, `triagem-qwen-9b-c2.jsonl`,
`triagem-qwen-9b-exemplos.jsonl`, `triagem-qwen-4b.jsonl`,
`confirmacao-p0.jsonl` e `sonda-qwen-9b.jsonl`. Para reproduzir a
confirmação congelada, use o comando de triagem do 9B com
`--suite confirmacao`. Para reproduzir a contingência, use o mesmo comando
de triagem com a tag e o digest do 4B.

## Projeção de 8.000 pedidos

A interpretação usa o tempo de parede sob concorrência na confirmação
(`76,2879 s / 60 = 1,2715 s/pedido`). Uma correção usa a mesma duração
como hipótese. Cada chamada investigativa usa `2,7597 s` da sonda
como proxy. A duração é `8.000 × (interpretação + taxa de correção × duração
da correção + taxa de investigação × chamadas adicionais × duração da chamada
+ backend)`. Acrescentamos 20% à duração calculada e uma hora de validação.
A coluna de 15/12 usa 22h como referência operacional para a meta técnica
da noite. Os horários-limite em BRT foram truncados ao minuto.

| Hipótese de correção, investigação e backend | s efetivos/pedido | Duração estimada | Duração com 20% | Início máximo para 16/12 às 10h | Início máximo para 15/12 às 22h |
| --- | ---: | ---: | ---: | --- | --- |
| 10% corrigidos, 15% × 2 chamadas, 0,20 s/pedido | 2,427 | 5h23min32s | 6h28min15s | 16/12 02h31 | 15/12 14h31 |
| 30% corrigidos, 30% × 3 chamadas, 0,40 s/pedido | 4,537 | 10h04min53s | 12h05min52s | 15/12 20h54 | 15/12 08h54 |

Correção real, prevalência, ETL, snapshot, persistência, backend e concorrência
integrada seguem pendentes de medição. Os 2,88 s/pedido de D25 são a referência
de planejamento. Uma projeção dentro do prazo depende das hipóteses indicadas.
A pontuação semântica e a ausência de validação fim a fim mantêm o lote
privado oficial suspenso até os gates posteriores.

## Gates de engenharia

- **Ambiente e precondições da DEV.** Verificados dentro do escopo da
  missão. As cópias revisadas das fontes oficiais listadas no início deste
  relatório seguem pendentes para confrontar a política e implementar os layouts.
- **Contratos e mocks.** 16 testes pytest passaram, incluindo integração
  mínima das interfaces e separação das visões de dados. Ruff, formatação
  e reprodução offline com lockfile passaram.
- **Benchmark.** Triagens Qwen, contingência e confirmação sintética
  executadas. S5 e benchmark de desenvolvimento privado pendentes.
- **Split.** Congelamento e diagnóstico exercitados com fixtures.
  Os 200 rótulos oficiais dependem da execução privada do candidato.
- **Baseline e Pacotes 1A/1B.** Gate técnico exige worktrees verificadas
  na mesma referência-base, com autoria e integração delimitadas. A
  abertura dos pacotes depende da coordenação. A pendência documental de
  1A é a cópia revisada do dicionário de layouts.

## Pacote 1A — Ingestão e recuperação sintéticas

Python 3.14.11 e SQLite 3.55.0 na conta DEV. Passaram 31 testes pytest,
incluindo os 16 anteriores, Ruff, verificação de formatação e `git diff --check`.
Os testes incluíram ambos os layouts XML, os três TXT, XLSX em múltiplas abas,
documentos truncados, fórmulas, caminhos ZIP inválidos, centavos com sinal,
escopo de lacunas, 26 candidatos sem corte, conflito material, referências
investigativas, falhas de cobertura e idempotência em snapshot somente leitura.

Sonda local com 10.000 ocorrências TXT sintéticas adicionais à fixture da
suíte. Uma construção levou 0,966 s. Em 30 consultas únicas por cenário,
abrindo o snapshot e executando o plano de recuperação inteiro, o tempo mediano
foi 0,40 ms por protocolo e 6,68 ms por valor exato. O percentil 95 pelo posto
`ceil(0,95 × 30)` foi 0,64 ms e 7,22 ms, respectivamente. Essa sonda usou
apenas os layouts e distribuições gerados no teste. Permanecem pendentes
medições do corpus privado, recuperação aproximada em escala e latência
integrada de interpretação, recuperação, verificação e política.

Em dois pedidos sintéticos, o diagnóstico minimizado excluiu uma lacuna
comprovadamente incompatível do primeiro e preservou a mesma lacuna, compatível
e sem protocolo, no segundo. O script privado valida pertencimento à partição
de desenvolvimento congelada antes de comparar escopo contra o total de
lacunas. [Protocolo e comandos](09_pacote_1a_dados.md).
# Pacote 1B — S5 Nano e qualidade da interpretação

Registro incremental do 1B (14/12/2026, conta `devprojeto`, Mac16,8 M4 Pro, Ollama 0.40.22,
dados exclusivamente sintéticos). Os resultados do Pacote 0 acima ficam preservados e
inalterados. A bateria de confirmação reservada do Pacote 0 (60 textos) **não foi executada
nem usada para calibrar** nesta etapa.

## S5 Nano Q4_K_M: identidade e triagem comparável

Identificador `hf.co/maritaca-ai/S5-nano-GGUF:Q4_K_M`, digest
`a8bddc17437f9b5e9c53672dd2b1c84c0b2196e842f849b989299a678aaadb48`, 3.455.881.965 bytes,
arquitetura `qwen35`, 4,33 B parâmetros, quantização Q4_K_M, sem marcação de modelo remoto.
O manifesto está no repositório de modelos padrão da conta (`~/.ollama/models`), não no
repositório `.tooling/` do Pacote 0. Servido por instância própria em loopback (porta 11438,
`OLLAMA_NO_CLOUD=1`, `Ollama cloud disabled: true`, `NUM_PARALLEL=2`), sem tocar o servidor do
aplicativo. Sem novo download nem pesquisa.

Mesmo benchmark do Pacote 0 (`evaluation.benchmark`, suíte `triagem` de 30 textos, perfil
`exemplos` p0-3, contexto 2.048, 384 tokens de saída, thinking desligado, temperatura 0,
seed 42, concorrência 2, aquecimento separado, mesmas métricas).

| Modelo (triagem P0) | Válidos | Acerto integral | Intenção | Menções | Precisão | Estados | Ausências | Ambiguidade | Lote | Pedidos/s | p50 / p95 | Memória |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| Qwen 9B (medido no P0) | 29/30 | 16/30 | 29 | 23 | 20 | 19 | 23 | 27 | 39,66 s | 0,756 | 1,89 / 3,97 s | 4,49 GiB |
| S5 Nano | 21/30 | 12/30 | 18 | 15 | 12 | 15 | 16 | 21 | 15,64 s | 1,918 | 0,91 / 1,48 s | 3,04 GiB |

Tokens entrada/saída do S5: 10.549 / 1.090; carga reportada 0,93 ms no lote (modelo já
residente após o aquecimento de 2,68 s, carga fria 2,04 s). **Conclusão:** o S5 Nano tem
throughput ≈2,5× o do Qwen 9B, mas é inferior em validade estrutural (9 falhas contra 1) e em
todas as dimensões semânticas. Não é superior; por isso **não** avançou para a confirmação
reservada. Também executado com o interpretador do 1B (abaixo) apenas como informação
adicional: 30/30 válidas, 24/30 integrais, 1,898 pedidos/s, mas com 2 omissões/inclusões de
menção ativa (falha semanticamente crítica) e 4 erros de intenção. Permanece como candidato de
velocidade a reavaliar se o gargalo for throughput; **o Qwen 9B segue como candidato
operacional provisório**, não aprovado definitivamente.

## Análise de erros do Qwen 9B (triagem de desenvolvimento, prompt p0-3)

Reexecução por caso da triagem de 30 textos com o prompt p0-3: 16 integrais (confere com o
P0) e 14 não integrais, 1 delas com schema inválido. Categorias (um caso por categoria):

| Categoria | Gravidade | Casos | Tratamento no 1B |
| --- | --- | ---: | --- |
| Alternativa sem evidência `e` (schema inválido na expansão) | auxiliar (estrutural) | 1 | Evidência e ambiguidade derivadas pelo backend a partir do texto |
| Data sem ano marcada como exata | auxiliar | 3 | Precisão de data e valor derivada de forma determinística do literal |
| Data relativa omitida ("semana passada") | moderada (amplia a busca; direção segura) | 2 | Recuperação por padrão determinístico (datas, valores, CNPJ, centro) |
| Inversão corrigida/afirmada ("Corrigindo, é Y") | **crítica** (busca o protocolo errado) | 3 | Estado reconciliado por marcadores textuais e ordem das menções |
| Alternativa não declarada (primeira opção afirmada) | **crítica** (falsa certeza) | 2 | Padrão "A ou B" => `alternativa` + ambiguidade derivada |
| Fornecedor classificado como protocolo | **crítica** | 1 (junto da anterior) | Validação de forma do campo; reclassificação ou descarte |
| Menções omitidas em pedido de intenção `outra` | auxiliar (o backend não usa) | 3 | Exemplo de intenção `outra` no prompt |
| Literal inexistente no pedido | **crítica** | 0 nesta amostra | Descarte + 1 correção permitida (D22); fail-closed |

(A linha de fornecedor/protocolo é uma sobreposição com um dos casos de alternativa e não
entra na soma de 14.)

## Interpretador 1B (prompt `1b-1` + reconciliação determinística)

`src/olx_finance/agent/interpretation.py`: o LLM extrai menções compactas; o backend valida
literais contra o texto, forma do campo, precisão, estados, evidências e ambiguidades, corrige
o que é determinístico e faz no máximo uma chamada de correção para falhas insanáveis; após
isso, descarta o que não validou ou escala por falha técnica (fail-closed). Mesmas condições de
inferência do P0 (contexto 2.048, 384 tokens, temperatura 0, seed 42, concorrência 2).

| Suíte | Modelo | Válidas | Acerto integral | Erros críticos | Correções LLM | Pedidos/s | Lat. média / p50 / p95 | Tokens ent./saída |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `triagem` (desenvolvimento; 30) | Qwen 9B | 30/30 | 30/30 | 0 | 0 | 0,693 | 2,88 / 3,17 / 4,11 s | 11.299 / 1.208 |
| `validacao_1b` (inédita, congelada antes da execução; 60) | Qwen 9B | 60/60 | 60/60 | 0 | 0 | 0,614 | 3,24 / 2,86 / 6,02 s | 22.933 / 2.579 |

Reparos determinísticos acionados: troca de estados corrigida/afirmada, negada→alternativa,
negada→corrigida, regeneração de evidência. **Leitura honesta:** a triagem foi usada no
desenvolvimento (sequência registrada: 28/30 na primeira versão, 27/30 após encurtar o prompt para
ganhar velocidade, 30/30 após acrescentar um exemplo de intenção `outra`), então 30/30 não é medida de generalização. A `validacao_1b` foi redigida antes da
execução e executada uma única vez, mas pertence à mesma família sintética (redações do autor
do código, com marcadores textuais claros); ela confirma que o ganho não é só memorização da
triagem, não que o sistema generalize a pedidos reais. Latência por pedido subiu (~1,6 s contra
~1,3 s da confirmação P0 sob concorrência 2) devido ao prompt mais longo e à validação.

## Fluxo completo com recuperação simulada (fumaça, Qwen 9B)

`evaluation/p1b/e2e_smoke.py`, 8 pedidos sintéticos, concorrência 1: 8/8 ações esperadas,
1,58 s/pedido (inclui o pipeline determinístico). Num pedido com instrução maliciosa embutida
o modelo classificou a intenção como `outra`; o resultado foi `pedir_informacao` (nunca envio).

## Projeção atualizada de 8.000 pedidos (hipótese, não medição do lote)

Interpretação sob concorrência 2: 1,63 s/pedido (`validacao_1b`: 97,73 s / 60). Sem
investigação, 8.000 × 1,63 s = 3h37; com 20 % de margem 4h20. Com as hipóteses do P0 (15 %
investigados × 2 chamadas × 2,76 s + 0,20 s de backend, correção 10 % × 1,63 s) resultam
2,66 s/pedido, 5h55 e 7h06 com margem, acima da meta de 2,88 s só com folga pequena. ETL,
snapshot, persistência e concorrência integrada seguem sem medição. A taxa de investigação
real depende dos defeitos reais do 1A.

## Pacote 2 — Integração e confirmação sintética

A bateria, os controles de liberação, a projeção e os comandos privados estão
no [relatório do Pacote 2](11_pacote_2_integracao.md). A confirmação original
volta a ser avaliada com o mesmo gabarito e com o prompt de exemplos do
Pacote 0.
