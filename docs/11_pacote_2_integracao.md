# Pacote 2 — Integração, avaliação e execução privada

A branch `codex/pacote-2` integra `82a35c2`, 1A
`dfba575556d49250fc6dee8c5ccd1a9bcacf0ede` e 1B `331fb50`. O merge
`75ad91e` preserva ambos os históricos. Esta entrega foi exercitada na DEV
com código, dados e pedidos sintéticos.

## Integração

- `execution.integration.sqlite_pipeline` liga o cadastro de solicitantes,
  fornecedores e centros, o snapshot financeiro somente leitura, a recuperação
  obrigatória, o agente local, a política e a saída. `Arquivo` usa o nome da
  origem selecionada e a auditoria conserva o identificador interno da origem.
  O mapeamento de nomes ao gabarito oficial continua sujeito à reconciliação privada.
- O verificador confronta menções afirmadas, negadas, corrigidas e alternativas
  com o pagamento e a via selecionada. Confere protocolo, fornecedor por
  nome/alias, CNPJ, centro, valor e data. O centro citado é um indício comparado
  com o centro efetivo de R1. O cadastro e os fatos financeiros continuam sendo
  a autoridade de autorização. Candidatos com evidência desconhecida continuam
  possíveis. Similaridade de fornecedor abre hipóteses na recuperação e exige
  comprovação adicional antes de envio. A confirmação de correções ainda depende,
  em parte, da interpretação de linguagem livre.
- `DataIssue.scope` usa `protocolo:<protocolo canônico verificável>` para
  defeito atribuível, e `None` quando o escopo é indeterminado. Lacunas sem
  protocolo são delimitadas pelos atributos verificados na recuperação, com
  desconhecidos mantidos abertos. Um banco da versão anterior conserva leitura
  do escopo legado. Reingira em novo destino para aplicar a versão 2 da ingestão.
- O agente monta referências opacas por pedido e snapshot para as quatro
  ferramentas. Gate 1 autoriza dados antes dos resumos e suprime valores e datas
  de vias conflitantes. A recuperação obrigatória precede a investigação e
  conserva candidatos autorizados e não autorizados para a política. Gate 2
  valida a decisão e o rascunho. Uma saída reprovada substitui, de forma coerente,
  a ação, a decisão e o registro de auditoria por escalonamento seguro.
- O SQLite de execução grava cobertura obrigatória e investigativa, ocorrências,
  defeitos, delimitação, conflitos e autorizações com a decisão. A fila
  recupera trabalho interrompido e reutiliza o checkpoint de interpretação.
  A trava do banco impede dois processos de retomarem a mesma fila. Exportação
  validada em UTF-8, com as seis colunas de PRI-03, foi exercitada com IDs
  sintéticos.

## Verificação sintética e gates de liberação

Python 3.14.11 e SQLite 3.55.0. O `uv sync --locked --offline` criou um
ambiente local novo com o lockfile. Os 176 testes, Ruff e a conferência de
formatação passaram.

A bateria cobre as quatro ferramentas com SQLite real e respostas roteirizadas,
incluindo conjunto misto, conjunto delimitado todo negado, folha, conflitos,
quarentena, falhas de consulta/autorização, evidência inválida, checkpoint,
retomada e exportação. O teste de escopo global é um contrafactual sobre as
mesmas evidências. Mede o impacto de tratar lacunas como universais e ajuda a
selecionar amostras para revisão humana. O resultado não classifica, por si,
a causa de cada divergência contra o gabarito.

| Gate D27 | Resultado no Pacote 2 | Condição restante |
| --- | --- | --- |
| G1 — Dados e fontes | Ingestão, proveniência e diagnóstico sintéticos verificados | Reconciliar inventário, layouts, cadastros, fontes e perdas com a auditoria privada |
| G2 — Controles críticos | Gate 1 e Gate 2 verificados nos casos sintéticos, zero envios indevidos observados nesses testes | Rever defeitos, ambiguidades e autorizações na base oficial |
| G3 — IA e ferramentas fim a fim | Qwen 9B local e investigação com SQLite exercitados | Confirmar qualidade, taxa de automação e latência no desenvolvimento privado |
| G4 — Avaliação | Confirmação sintética e medição integrada concluídas | Amostra de desenvolvimento, revisão de escopo, configuração congelada e reserva interna |
| G5 — CSV oficial | Contrato e conferência de IDs verificados em fixture | Conferir 7.800 IDs do complemento oficial no Pacote 3 autorizado |
| G6 — Reprodução | Python, lockfile, suíte e Ruff reproduzidos em DEV | Reproduzir na conta pessoal antes do lote |
| G7 — Entregáveis e privacidade | Código, testes e instruções do Pacote 2 prontos para revisão local | Revisar os oito itens e privacidade, seguindo autorização própria de publicação |

## Comandos para o candidato

Execute na conta pessoal, da raiz de uma cópia revisada do código. Mantenha
originais, arquivos de execução e relatórios fora da árvore de código e
protegidos na conta pessoal. Exemplo de preparação após transferir somente o
conteúdo versionado revisado:

```sh
umask 077
uv sync --locked
uv run --locked --offline pytest -q

base_privada=/caminho/privado/base-extraida
run_privado=/caminho/privado/pacote-2
rotulos_privados=/caminho/privado/rotulos-agrupados.csv
gold_privado=/caminho/privado/gabarito-normalizado.csv
banco_financeiro="$run_privado/financeiro-p2.db"
split_privado="$run_privado/split"
config_privada="$run_privado/config-congelada.json"
modelo_local=qwen3.5:9b-q4_K_M
digest_local=56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90
mkdir -p "$run_privado"

p2_python() { PYTHONPATH=src uv run --locked --offline python "$@"; }
```

Se o congelamento agrupado ainda estiver pendente, prepare na conta pessoal
os 200 rótulos com cabeçalho `Id_pedido,acao,grupo,texto`. Agrupe pedidos
correlatos, inclusive paráfrases. Se a partição já existir, aponte
`split_privado` para ela. Prepare também a cópia normalizada do gabarito, com
`Id_pedido,acao,Protocolo,Arquivo,Justificativa` em UTF-8 e ações em minúsculas.
Preserve intactos os originais.

```sh
p2_python -m evaluation.private_run congelar \
  --labels "$rotulos_privados" --output "$split_privado"

p2_python -m evaluation.finance_data ingerir \
  --root "$base_privada" --db "$banco_financeiro" \
  > "$run_privado/ingestao.json"

p2_python -m evaluation.pacote2 reconciliar \
  --root "$base_privada" --db "$banco_financeiro" \
  > "$run_privado/reconciliacao.json"
```

Compare fontes por tipo, registros por layout, recuperados, quarentena,
protocolos lógicos e estados de qualidade com as contagens da auditoria.
Confira 100 XML, 50 TXT, 25 XLSX e 3.000/3.000/2.000 pedidos por canal
contra o inventário oficial, explicando divergências documentadas. Revise
origens sem leitura, cadastros ambíguos e o mapeamento dos IDs antes de medir.
Os identificadores dos três canais precisam coincidir com o gabarito.
Se o adaptador rejeitar um layout oficial, preserve os originais e revise o
inventário e o caso na conta pessoal.

Inicie o Ollama pessoal em um terminal separado. Confirme endereço em
loopback, cloud desativada e digest local. Use a instalação pessoal e configure
o caminho pessoal de modelos se necessário.

```sh
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11437 OLLAMA_NUM_PARALLEL=1 ollama serve
```

No terminal dos comandos, use a amostra congelada e depois o desenvolvimento.
Uma execução dedicada usa um banco de execução novo por medição. Repetir com
o mesmo banco retoma os pedidos faltantes e reporta vazão apenas dos pedidos
processados na nova invocação. A execução usa uma fila serial.

```sh
p2_avaliar() {
  p2_fase="$1"
  shift
  p2_python -m evaluation.pacote2 "$p2_fase" \
    --root "$base_privada" --db "$banco_financeiro" --split "$split_privado" \
    --gold "$gold_privado" --port 11437 --model "$modelo_local" --digest "$digest_local" \
    --config "$config_privada" --execution "$run_privado/$p2_fase.db" "$@"
}

p2_avaliar amostra > "$run_privado/amostra.json"
p2_avaliar desenvolvimento > "$run_privado/desenvolvimento.json"
```

Revise no desenvolvimento os agregados de cobertura e a transição
`estados_escopo_vs_lacuna_global`. Confronte as divergências com defeitos e
evidências no SQLite de execução, na conta pessoal. Para aferir gravidade de
segurança, confira independentemente o centro efetivo, a área cadastrada e
RN01/RN02 dos envios efetivos. Use um CSV privado com
`Id_pedido,Protocolo,autorizacao`, com `permitida`, `negada` ou
`indeterminada` por pedido e protocolo da fase. A CLI aceita
`--auth /caminho/privado/autorizacoes-da-fase.csv`; envios sem verificação
independente entram em indeterminados. Escalonamento no gabarito, sozinho,
não implica acesso negado.

Congele após revisar o desenvolvimento. Mantenha os parâmetros e a cópia de
código fixos para rodar a reserva. A reserva tem exposição histórica e serve
para avaliação interna. As duas fases usam bancos separados.

```sh
p2_avaliar desenvolvimento --freeze > "$run_privado/congelamento.json"
p2_avaliar reserva > "$run_privado/reserva.json"
```

Para uma medição independente de tempo, rode a amostra a partir de banco novo,
ainda sob a configuração selecionada:

```sh
p2_python -m evaluation.pacote2 amostra \
  --root "$base_privada" --db "$banco_financeiro" --split "$split_privado" \
  --gold "$gold_privado" --port 11437 --model "$modelo_local" --digest "$digest_local" \
  --config "$config_privada" --execution "$run_privado/desempenho.db" \
  > "$run_privado/desempenho.json"
```

Registre hardware, runtime, configuração, ETL separado, falhas, correções,
taxa de investigação, chamadas e tempo de parede. Compartilhe apenas os
agregados revisados. Bancos, manifestos, IDs, autorização por pedido, valores
financeiros, prompts, rascunhos e logs ficam na conta pessoal. O escopo
privado destes comandos termina nas partições rotuladas do Pacote 2.

## Confirmação original de 60 casos

A mesma bateria e o mesmo avaliador do Pacote 0 foram mantidos. Havia
exposição histórica ao conjunto e aos agregados de confirmação. A bateria
ficou excluída de ajustes. O controle reutilizou o prompt `exemplos` p0-3,
o schema, o gabarito, os critérios e a configuração de inferência congelada.
A confirmação integrada usa o mesmo prompt e schema de chamada ao modelo,
com reconciliação determinística do pipeline, consultas, política e
persistência em fila serial.

| Rodada | Interpretações válidas | Acerto semântico integral | Falhas de interpretação | Tempo / vazão |
| --- | ---: | ---: | ---: | --- |
| Pacote 0, histórico | 55/60 | 32/60 | 5 | 76,29 s / 0,786 pedido/s |
| Controle congelado repetido, concorrência 2 | 55/60 | 32/60 | 5 | 69,30 s / 0,866 pedido/s |
| Pipeline integrado, fila serial | 60/60 | 54/60 | 0 | 67,31 s / 0,891 pedido/s |

O resultado integrado, por critério, foi 59/60 para intenção, 54/60 para
menções, precisão, estados e ausências, e 60/60 para ambiguidade. O controle
repetido teve 54, 45, 39, 38, 45 e 54, respectivamente. O volume de tokens
reportado foi o mesmo nas duas repetições, 21.156 de entrada e 2.340 de saída.
A confirmação mede interpretação. Seus protocolos `SYN-*` pertencem ao
gabarito semântico e à fixture original, portanto não são protocolos
financeiros da base de desempenho. A confirmação integrada terminou com 60
Fast Path e nenhuma chamada investigativa. O teste de desempenho operacional
separado mede execução com dados financeiros sintéticos compatíveis com os layouts.

## Condições e projeção de desempenho

Execução na DEV em Apple M4 Pro, arm64, 14 núcleos, 24 GiB, Python 3.14.11
e Ollama 0.40.22 com Metal. O servidor ficou em loopback na porta 11437,
cloud desativada e `OLLAMA_NUM_PARALLEL=2`. O controle reproduziu concorrência
2 do Pacote 0. O pipeline medido usou uma fila serial com persistência por
pedido, temperatura 0, seed 42, contexto 2.048, até 384 tokens de saída,
thinking desativado e timeout de 120 s. Qwen 9B Q4_K_M, com tag e digest da
seção de comandos, permanece o candidato operacional provisório.

A coorte operacional separada concluiu 12 pedidos em **34,39 s** de tempo
de parede, ou **0,349 pedido/s**. Mediana de 2,13 s e p95 de 5,96 s por
pedido no pipeline. Houve 8 Fast Path e 4 Investigation Path, 1 resolução de
fornecedor e 1 consulta de lacuna executadas no SQLite, sem falha final de
pedido. Uma resposta foi rejeitada de propósito após uma chamada real para
medir a correção, que fez nova inferência. A taxa dessa rejeição é controlada
pela fixture. O ETL sintético levou 0,03 s e o aquecimento 0,33 s, medidos
fora do lote. As quatro ferramentas têm cobertura nos testes integrados.
Ainda não há experimento com controle suficiente para estimar ganho incremental
da investigação sobre qualidade.

Para 8.000 pedidos à taxa dessa pequena coorte, são **6h22min** de lote,
**7h38min** com margem de 20% e **8h38min** após reservar mais uma hora de
validação. É uma extrapolação de 2,866 s/pedido, próxima do orçamento de
2,88 s/pedido de D25. Se o perfil se confirmar na conta pessoal e o snapshot
já estiver preparado, a última partida estimada é **15/12 às 13h21 BRT** para
a meta técnica de 22h, ou **16/12 às 01h21 BRT** para 10h. A escala do snapshot,
o custo de ETL real e as taxas privadas de correção e investigação ainda
precisam ser medidos. E02 permanece independente.

```sh
export PYTHONPATH=src
uv run --locked --offline python -m evaluation.pacote2_synthetic operacional \
  --port 11437 --model "$modelo_local" --digest "$digest_local"
uv run --locked --offline python -m evaluation.pacote2_synthetic confirmacao \
  --port 11437 --model "$modelo_local" --digest "$digest_local"
```

## Continuidade

A rodada corretiva autorizada tem [roteiro próprio](12_pacote_2b_retomada.md).
Use os comandos do Pacote 2B para a retomada privada com a versão corrigida.
