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

## Missão Evidências v1.1 — Preflight DEV de 16/12/2026

**Primeira passagem do preflight: bloqueada.** A base foi
inspecionada em leitura no commit
`66e27a7bd6c9ea08a30a4b4db892216055381c0e`, o atendimento contextual
historicamente reprovado. A outra worktree investigativa, no commit
`869e8c8c9ea62571b9dc35beef9854477b2f0a3b`, parte da base PI-R comum e
entrega apenas triagem. O commit contextual contém as três ações e
concentra a reutilização pretendida. A worktree contextual e os
metadados compartilhados do Git estavam fora da escrita da sessão.
Nessa passagem, nenhum candidato novo foi implementado ou congelado.

| Controle | Resultado observado |
| --- | --- |
| Dependências e SQLite | `uv` 0.13.15 instalou o lockfile offline em ambiente temporário. Python 3.14.11, SQLite 3.55.0. Criação, inserção e consulta FTS5 em memória confirmadas. |
| Regressão da base | 678 testes aprovados em 20,48 s com `uv run --locked --offline pytest -q -p no:cacheprovider`. `ruff check .` aprovado e 96 arquivos já formatados. A suíte mantém o veredito histórico separado. |
| Sonda documental | Seis arquivos sintéticos, duas sondas por formato TXT/XML/XLSX, com um marcador em cada arquivo em conteúdo estruturado com extensão de layout ou conteúdo livre. SHA-256 original conferido em 6/6. O campo `occurrences.raw` reteve o marcador em 6/6 e os campos normalizados consultados de protocolo, nome e identificador de fornecedor em 0/6. Isso demonstra uma lacuna na representação normalizada para esta sonda. |
| Consulta de referência local | Trinta varreduras diretas dos seis arquivos, com busca literal em TXT/XML e leitura de células XLSX. Marcador localizado nas seis origens em cada varredura. p50 de 1,624 ms e p95 de 1,861 ms por varredura. Ingestão de toda a fixture sintética com as sondas em 22,9 ms. Trata-se de leitura literal de laboratório, sem validação de vínculo, índice de produção ou medição por pedido. |
| Endpoint e privacidade | O catálogo público exibiu Flash 1214 como `deepseek/deepseek-v4.1-flash-1214` e anunciou DeepInfra a US$ 0,098 / 0,294 / 0,00294 por milhão de tokens de entrada, saída e leitura em cache. StepFun aparecia a US$ 0,075 / 0,30 / 0,0015 na mesma ordem. As tarifas eram promocionais. A consulta direta do DEV falhou na resolução DNS de `openrouter.ai`. Ficaram sem verificação o ID aceito pela API, slug efetivo do endpoint, condições de retenção, parâmetros, quotas da conta, saldo e continuação com ferramenta nativa. Nenhum provedor foi fixado. |
| Isolamento da credencial | O arquivo dedicado era regular, de `devprojeto`, com modo 600. O teste de acesso confirmou leitura permitida ao processo genérico DEV. O conteúdo da chave permaneceu fechado. O runtime exclusivo e a política efetiva de logging da conta ficaram sem comprovação. |
| Disponibilidade do auditor | Claude Code 2.1.347 disponível por caminho absoluto. `auth status` informou sessão sem login. O ensaio de barreira por `sandbox-exec` foi recusado pelo ambiente antes do teste de escrita. Auditoria independente não iniciada. |

Tarifas de catálogo são referências públicas, sem cobrança observada.
[Catálogo OpenRouter](https://openrouter.ai/deepseek/deepseek-v4.1-flash-1214)
· [Roteamento de provedores](https://openrouter.ai/docs/guides/routing/provider-selection)
· [ZDR](https://openrouter.ai/docs/guides/features/zdr)

**Medição integrada desta missão:** 0 pedidos e 0 chamadas de inferência.
O dispêndio incremental desta execução no OpenRouter foi de US$ 0,00.
Saldo e cobrança da conta ficaram sem conferência remota. Não há
medição de ganho investigativo, tokens, cache, custo por resposta,
latência do modelo, retries, Fast Path, vazão do agente ou retomada com
o provedor. Os experimentos manuais com ferramentas simuladas e a
suíte histórica continuam evidências distintas. O ensaio integrado e
o parecer independente ficaram pendentes.

**Viabilidade dos 7.800 pedidos:** indeterminada. Na projeção
condicional da janela iniciada às 01h47m47, o piso seria de 19,61
pedidos/min até as 14h ou 39,46 pedidos/min até as 10h, com 75 minutos
de DEV, 60 de preparação e validação privada, 2 horas de revisão e
margem de 20% sobre o processamento. São pisos de planejamento. A
vazão observada é a de seis leituras documentais por sonda, sem
capacidade demonstrada para processar pedidos. O lote oficial ficou
fora da execução.

### Retomada com orçamento simulado e execução autenticada separada

As permissões pontuais permitiram gravar apenas na worktree isolada
olx-evidencias-v11 e nos metadados necessários do Git, além de consultar o
catálogo público. Os dois caminhos examinados no catálogo resolveram para
deepseek/deepseek-v4.1-flash-1214. O endpoint deepinfra/fp8 estava na lista ZDR
e anunciava ferramentas e parâmetros de raciocínio. O endpoint StepFun desse
modelo não aparecia na lista consultada. A tarifa promocional publicada de
DeepInfra era de US$ 0,098 de entrada, US$ 0,294 de saída e US$ 0,00294 de
leitura em cache por milhão de tokens. A configuração está fixada em
deepinfra/fp8, com fallback desabilitado, ZDR, coleta negada, suporte a
parâmetros obrigatório e tetos de US$ 0,20 e US$ 0,60 por milhão de tokens de
entrada e saída, respectivamente, sem preço por requisição. O orçamento
reserva como pior caso o contexto inteiro de 1.048.576 tokens, mais 1.024 de
saída incluindo raciocínio, a preço cheio e sem cache. A reserva pessimista
por chamada é de US$ 0,2103296. O limite global é US$ 5, com US$ 0,50
reservados para a auditoria.
[Catálogo do modelo](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash-1214/endpoints)
· [Lista ZDR](https://openrouter.ai/api/v1/endpoints/zdr)
· [Regras de roteamento](https://openrouter.ai/docs/guides/routing/provider-selection)

Um subprocesso protegido leu o diff, teve a escrita recusada em arquivo de
teste e confirmou Claude Code 2.1.347 autenticado por claude.ai no plano Pro,
sem egress nessa checagem e sem acesso ao diretório da chave do OpenRouter.
A chave não foi aberta pelo Codex. O candidato autorizou a implementação
com transporte simulado e a execução autenticada em seu Terminal DEV.

#### Resultados medidos em DEV sintético

| Controle | Resultado |
| --- | --- |
| Regressões | 689 testes aprovados com Python 3.14.11 e lockfile offline. Ruff lint e formatação aprovados. |
| Contraprova sem LLM | A consulta estruturada de controle não apontou o conflito sem protocolo da sonda E06 nas três origens. A recuperação combinada encontrou conflito em TXT, XML e XLSX. O controle E07 manteve o envio simulado diante do mesmo valor de fornecedor alheio. Protocolo pertinente em coluna não mapeada e centro concorrente apesar da extração aparentemente válida também produziram impedimento. |
| Tool calling simulado | Validou dois IDs na mesma resposta, continuação com mensagem assistant e reasoning_details intactos, recusa de shell e resposta por ID. Na sonda de expansão, uma busca por termo de fornecedor recuperou nova evidência, mantendo a lacuna aberta. A hipótese fabricada não gerou envio. |
| Falhas e orçamento | Erro de consulta obrigatória bloqueou envio. Os testes conservaram reserva após reabrir o SQLite, bloquearam duplicatas, pararam antes de nova inferência sem saldo seguro e preservaram a reserva da auditoria. |
| Lote simulado | 30 pedidos em 15 cenários com duas formulações cada, 30/30 ações conforme o gabarito sintético, 30 IDs exportados após reabertura do checkpoint. 8 envios simulados, 4 perguntas e 18 escalonamentos. 52 respostas simuladas, 12 buscas documentais investigativas e 6 consultas de lacuna. Zero falhas técnicas observadas no lote. |
| Medição local | 0,044064 s de ingestão e 0,203111 s no total. p50/p95 de 3,743/7,476 ms por pedido. Na via rápida, 18 pedidos e p50/p95 de 2,620/4,847 ms. Na investigativa, 12 pedidos e p50/p95 de 6,185/8,290 ms. Vazão local com transporte simulado de 8.862,16 pedidos/min, incluindo ingestão e retomada. |

Snapshot do ensaio
snap-96f1b3df34ab6f9ac48788b48d84f21135363c2646d656a42212b390478f9095.
Skill carregada com SHA-256
909d1d6e227c571d9d7e9129a505d1e5dfa879cc6782c7da8ecb3811c998459b.
A configuração do checkpoint inclui snapshot, Skill, perfil, índice
documental-1.1, inventário EVIDENCIAS-1.1 e revisão CONTEXTUAL-1.0.
Os cálculos de percentis usam o posto superior. Os tokens do transporte
simulado não foram considerados medidas. Custos efetivos desta execução no
OpenRouter foram US$ 0,00, com zero chamadas autenticadas.

#### Reprodução no Terminal da conta devprojeto

Faça as etapas somente na worktree isolada do commit congelado. O terminal
deve operar com saldo disponível, chave dedicada sem reset ou BYOK, recarga
automática desligada, ZDR efetivo, coleta vedada e logging opcional de
conteúdo desativado. A confirmação do operador é explícita no argumento.
O programa recebe a chave apenas pelo descritor 3, valida dono e modo 600,
fecha o descritor depois da leitura e usa o segredo só no cabeçalho HTTPS
do host fixo. O livro SQLite e o checkpoint ficam em
~/.local/state/olx-evidencias-v11, com modo 700 no diretório. Use o mesmo
livro para todas as chamadas desta missão. Uma tentativa de entrega
incerta mantém a reserva e bloqueia o reenvio automático.

~~~sh
olx_dev=/Users/devprojeto/Projetos/OLX_Case_NextIA_Financeiro
olx_work=/Users/devprojeto/.codex/worktrees/olx-evidencias-v11/OLX_Case_NextIA_Financeiro
cd "$olx_work" || exit 1
git rev-parse HEAD
UV_CACHE_DIR="$olx_dev/.tooling/uv-cache" \
UV_PYTHON_INSTALL_DIR="$olx_dev/.tooling/python" \
  "$olx_dev/.tooling/bin/uv" sync --locked --offline
/usr/bin/env -i PATH=/usr/bin:/bin PYTHONPATH="$PWD/src" \
  "$PWD/.venv/bin/python" -B -m evaluation.evidencias_v11 \
  preflight --privacidade-confirmada 3<"$HOME/.config/olx-case/openrouter.key"
~~~

A primeira tentativa autenticada fez uma inferência sem chamada de ferramenta
e liquidou US$ 0,000046648. A resposta direta era admissível com a seleção
automática de ferramenta. O erro não preservou os contadores de tokens.
Esse registro permanece no livro e o preflight continua pendente.

A tentativa corrigida tem ID fixo olx-evidencias-v1.1-preflight-ferramenta-forcada-01.
Ela consulta o limite da chave, exige consultar_codigo pelo nome no primeiro
turno e pede JSON somente no segundo. O backend mantém a mensagem original
com os detalhes de raciocínio, devolve o resultado associado ao ID da
ferramenta e confere o nonce exato. O recibo agregado inclui o uso disponível
e a contabilidade em caso de falha. A reconciliação remota segue após uma
sonda concluída. Compartilhe somente o JSON agregado e preserve o livro.
Se a sonda passar, o modo sintetico-real executa as mesmas fixtures geradas
pelo código e exige a aprovação da sonda no mesmo livro e versão da Skill.
Se a auditoria independente autorizada precisar reproduzir a sonda real,
o candidato pode executar preflight-auditoria no mesmo Terminal e livro,
com a reserva da auditoria, sem entregar a credencial ao auditor.

**Estado de liberação.** Pendente de sonda autenticada, medição integrada
com OpenRouter e parecer independente único de Claude Opus com esforço
Alto. Não há parecer neste registro. O backend trata registros brutos
sem papel ou autorização comprovados como impedimento, sem projetar
texto bruto. Os resultados simulados não demonstram interpretação real
desses registros, cobrança, rate limits, latência de rede, vazão real ou
viabilidade para os 7.800 pedidos. O lote e os dados oficiais permanecem
fora da execução.

## Missão v1.2 — Intervenção focalizada final

A base preservada é 435c9d95d0b789db32a6203a8f0eac76daef268e.
A v1.2 reconhece deterministamente a equivalência integral de XML pela
prova já existente, com registro de cobertura obrigatória. O seletor
considera somente operações executáveis e registra a fundamentação da
pergunta anterior. O modelo escolhe consultas nativas em fase sem
formato imposto e conclui em turno JSON separado. Apenas evidência
verificada pelo backend altera identificação, conflitos e autorização.

O perfil OpenRouter mantém DeepSeek Flash 1214 via deepinfra/fp8 com
ZDR, coleta negada e sem fallback. Interpretação tem 1.024 tokens de
saída e raciocínio baixo. A desativação do raciocínio não tem
comprovação operacional neste endpoint. Investigação usa esforço baixo
e teto de 8.192 tokens, incluído na reserva por chamada. Não há retry
automaticamente faturável. A reserva de entrega incerta permanece no
livro. O runner usa um coordenador SQLite e limita a execução a quatro
sessões independentes. O banco de execução v1.2 tem nome próprio para
preservar o checkpoint v1.1. O livro de gastos é o mesmo.

A referência real v1.1 permanece 26/30 ações corretas, 16,61 pedidos/min
e zero ferramentas investigativas registradas. As fixtures v1.2 mantêm
os 30 controles e acrescentam quatro pedidos em dois cenários de
expansão documental, com gabarito definido antes da execução. O ensaio
simulado com quatro sessões preservou os 34 IDs e as ações esperadas,
incluindo pergunta em permissões mistas e segunda via. Esse ensaio
reproduz os limites, a instrumentação e a retomada. O ganho agentivo e
a vazão do provedor exigem o recibo autenticado. A suíte offline passou
com 697 testes antes do congelamento.

Use o Terminal da conta devprojeto e confira o commit da worktree
isolada v1.2. Reutilize o livro em ~/.local/state/olx-evidencias-v11.
A CLI continua em evaluation.evidencias_v11. Execute preflight e, se
passar, sintetico-real. Cada chamada autenticada recebe a chave somente
pelo descritor 3. Preserve e compartilhe somente os recibos agregados.
A validação autenticada fica sujeita à privacidade já configurada,
saldo verificado e auditoria independente antes de liberação.

## Missão v1.3 — Liberação operacional focalizada

Protegeu o candidato v1.2 contra A1, corrigiu M3, conferiu M4 em modo somente leitura (0
divergências) e preparou o teto de US$ 7 e a execução privada. Transporte simulado; nenhuma
chamada ao OpenRouter, nenhum dado oficial. A avaliação dos 200 e o lote não foram executados.
[Relatório completo](15_liberacao_operacional_v13.md)

## Candidato final e perfil contingencial

O handoff anterior registrou 197 pedidos com checkpoint e 200 pedidos em 712 s com quatro
workers na execução `bb3c29b`. A investigação complementar foi chamada em 134 pedidos e mudou
a ação em zero naquela execução. Esses números pertencem à referência histórica. A qualidade,
a vazão e o custo da versão corrigida dependem do replay e da avaliação integrada no perfil
explicitamente registrado. Os 200 rótulos tiveram exposição durante o desenvolvimento.

Nesta retomada, Ruff check, Ruff format e a sintaxe do roteiro passaram. O comparador sintético
aceitou a mudança em `duration_ms` e rejeitou mudanças de evidência e de ordem das listas. A
sessão não fez chamadas ao provedor, com dispêndio de US$ 0,00. O roteiro privado coleta os
agregados da versão corrigida para substituir as referências históricas na entrega.
[Roteiro de validação](18_validacao_candidato_final.md)
