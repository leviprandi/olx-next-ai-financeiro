# Pacote 2B — Compatibilidade e retomada privada

O candidato aprovou integralmente a missão corretiva e os commits locais em
14/12/2026. A branch `codex/pacote-2b` parte de
`9a2b9afaebf14761fce8ab10642bb9b3fa70c85c`. A validação nesta branch usa
somente fixtures sintéticas na DEV. O Pacote 3 continua bloqueado até a
conclusão e aprovação expressa da validação privada. E02 segue suspenso.

## Inspeção consolidada

| Área | Classificação | Evidência e tratamento |
| --- | --- | --- |
| CSV dos pedidos | Incompatibilidade confirmada na execução privada | Diagnóstico sanitizado `csv_requests → reference`. Uma data local válida era rejeitada apenas pela ausência de offset. O adaptador valida o horário civil e aplica São Paulo como premissa documentada do layout. Instantes explícitos são convertidos sem alteração do instante. |
| Slack | Incompatibilidade demonstrada por inspeção | O layout documentado traz `pedido_id`. A lista de chaves antiga o omitia e podia usar `ts` como ID. O envelope oficial exige ID explícito, mantém o ID como texto, resolve `user` contra `id_slack` e converte o instante Unix sem arredondamento. A forma legada em lista continua legível para diagnóstico e os IDs legados por timestamp bloqueiam o preflight. |
| EML | Incompatibilidade confirmada em preflight privado, correção validada em fixtures | Na versão `5919b84`, o diagnóstico sanitizado encontrou 0/2.000 correspondências exatas e 2.000/2.000 ao ignorar caixa. A correção usa `casefold()` na comparação entre o nome-base e a parte local do `Message-ID`. O ID canônico mantém a grafia do nome-base. Se dois membros EML tiverem nomes-base equivalentes por caixa, ambos são rejeitados e contabilizados como `identificador_eml_colisao_de_caixa`. Formatos inválidos e IDs divergentes continuam bloqueantes. A ausência de `Message-ID` mantém seu diagnóstico anterior. |
| Data nos três canais | Compatibilidade sintética | Offset explícito conserva o instante. EML usa o parser RFC e rejeita offset desconhecido, inclusive `-0000`. O diagnóstico separa ausência, sintaxe inválida, horário ambíguo e horário inexistente. A localização de data civil CSV testa ambos os folds por ida e volta via UTC. O fuso efetivo do gerador CSV ainda é uma premissa. |
| Referências relativas | Incompatibilidade demonstrada por teste e inspeção | Recuperação usava dia civil local, enquanto o verificador podia usar o dia UTC. Os dois passam a usar São Paulo, com uma regra comum para dia e mês sem ano. Datas e normalização dos comprovantes persistidos são preservadas. |
| Cadastro | Compatibilidade sintética | Os aliases persistidos já reconhecem `email` e `id_slack`. A área e o nome declarados no pedido ficam sem autoridade. Remetentes ausentes, ambíguos ou conflitantes mantêm AUT-01 e AUT-04. |
| Gabarito e exportação | Incompatibilidade de entrada demonstrada | O avaliador esperava a forma interna com `Justificativa`; a fonte oficial termina em `motivo`. O leitor aceita ambos os cabeçalhos de cinco colunas, conserva campos vazios, listas e referências e exige 200 IDs únicos. A saída oficial continua `Id_pedido,acao,Protocolo,Arquivo,Justificativa,resposta_rascunho`. |
| XML, TXT e XLSX financeiros | Compatibilidade sintética existente, qualidade privada pendente | Revisados limites e quarentena de XML, sinais e codificações de TXT, fórmulas e limites de XLSX. Nenhuma mudança em parsers financeiros, normalização persistida, cadastro, proveniência ou schema. O inventário, os testes D27 e a comparação de lacunas existentes continuam aplicáveis. |
| Snapshot | Reutilização condicional demonstrada | A correção atua nos pedidos e na normalização de indícios em consulta. A ingestão financeira continua v2, schema 1. O preflight abre o snapshot somente leitura, exige journal DELETE e ausência de WAL ou journal pendente, roda integridade e chaves estrangeiras, valida o identificador SHA-256 da ingestão publicada e confronta caminhos, disponibilidade, bytes e SHA-256 de origem sem rodar o parser. Não repita o ETL se a conferência passar. |
| Checkpoints e partição | Compatibilidade sintética | O snapshot financeiro pode ser o mesmo. As filas, decisões e checkpoints de 2A ficam preservados e separados. A revisão de entrada 2B entra no hash junto com snapshot, código, consulta, prompts, limites, partição e pedidos, inclusive evidência temporal. Um banco 2B retoma a fase se o hash inteiro coincidir. As partições congeladas são verificadas e reutilizadas quando válidas. |
| Segurança da avaliação | Insumo privado pendente | O avaliador existente separa compatibilidade com o gabarito de autorização independente. A folha de revisão local já vem com os pares de envio e estado inicial indeterminado. Nenhuma classificação é inferida do rótulo ou da ação do agente. |

A regra conservadora para uma data local não determinável é interromper a
preparação da avaliação e registrar a categoria de qualidade. Um pedido com
referência inválida não entra no contrato temporal e não é contado como
avaliado ou convertido em escalonamento por conveniência. O preflight
continua nos demais pedidos ou canais quando os limites estruturais permitem.
Erros de cabeçalho, arquivo ou envelope ficam separados dos defeitos
individuais. Falhas de identidade resolvíveis pela política permanecem
nos agregados e no fluxo de segurança original.

A origem e o valor bruto da referência permanecem nos originais. Nas fases
rotuladas o banco privado guarda também a evidência temporal, com fonte e
convenção, em checkpoint separado da interpretação. O relatório contém
apenas totais e categorias fixas. A conferência dos 7.800 consiste em parsing,
integridade dos IDs e complemento do treino. A inferência permanece restrita
à fase rotulada escolhida.

## Retomada na conta pessoal

### Repetir somente o preflight após a correção EML

Use o kit completo do novo commit. Coloque o tar e o manifesto na subpasta
`/Users/Shared/OLX_Transferencia/olx-pacote2b-eml`. O roteiro abaixo usa os
mesmos nomes de arquivo e prefixo de extração do kit original. Confira os
dois hashes contra os valores fornecidos na entrega antes de extrair.

```bash
(
  set -e
  umask 077
  mkdir -m 700 "$HOME/OLX-Pacote2B-EML"
  cd "$HOME/OLX-Pacote2B-EML"
  cp /Users/Shared/OLX_Transferencia/olx-pacote2b-eml/{olx-pacote2b.tar.gz,SHA256SUMS} .
  shasum -a 256 SHA256SUMS
  shasum -a 256 -c SHA256SUMS
  tar -xzf olx-pacote2b.tar.gz
  cd olx-pacote2b
  export OLX_BASE="$HOME/OLX/base-extraida"
  export OLX_P2="$HOME/OLX/validacao-p2-9a2b9af"
  bash scripts/retomar_pacote2b.sh preflight
)
```

Ajuste os caminhos aos mesmos diretórios privados da execução anterior.
O preflight reutiliza o snapshot existente em modo somente leitura. Confira
as contagens de 3.000 CSV, 3.000 Slack, 2.000 EML, os 200 IDs rotulados e o
complemento de 7.800 IDs. A unicidade exata entre canais e a correspondência
exata com o gabarito continuam obrigatórias. Essa etapa roda sem inferência
e o resultado permanece pendente até a conferência na conta pessoal.

### Procedimento geral depois do preflight

Transfira o tar do **commit corretivo** para a conta pessoal pelo procedimento
autorizado em `/Users/Shared/OLX_Transferencia` e confira o SHA-256 informado
na entrega. Mantenha o tar e a árvore extraída separados dos originais e dos
resultados. Quando o kit estiver nessa pasta, use:

```bash
umask 077
mkdir -m 700 "$HOME/OLX-Pacote2B"
cd "$HOME/OLX-Pacote2B"
cp /Users/Shared/OLX_Transferencia/olx-pacote2b/{olx-pacote2b.tar.gz,SHA256SUMS} .
shasum -a 256 -c SHA256SUMS
tar -xzf olx-pacote2b.tar.gz
cd olx-pacote2b
uv sync --locked --offline
uv run --locked --offline pytest -q
```

O hash SHA-256 do tar deve coincidir com o valor desta
entrega. Reutilize Python 3.14.11, uv, cache e peso já preparados na conta
pessoal. Se `.venv` da versão anterior já está disponível, pode apontar
`UV_PROJECT_ENVIRONMENT` para ela antes do sync offline. O script desabilita
cloud e requer o Ollama 0.40.22 em loopback, com
`qwen3.5:9b-q4_K_M`, `Q4_K_M` e digest
`56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90`.
O contexto é 2.048, geração máxima 384, seed 42, temperatura 0, thinking
desativado e fila serial. Use o ambiente privado com acesso externo desligado.

Ajuste os dois caminhos para os diretórios já usados. A primeira linha
consolidada executa preflight, reconcilia, preserva ou congela o split e,
quando os insumos estiverem prontos, avalia amostra e desenvolvimento.
A amostra é a primeira medição de parede do pipeline integrado. O comando
`preflight` está disponível separadamente para executar só a verificação
sem inferência. Os resultados novos vão para `$OLX_P2/pacote2b`.

```bash
export OLX_BASE="$HOME/OLX/base-extraida"
export OLX_P2="$HOME/OLX/validacao-p2-9a2b9af"

bash scripts/retomar_pacote2b.sh retomar
```

O caminho padrão do banco é `$OLX_P2/financeiro-p2.db`. Se necessário,
informe `OLX_DB`, `OLX_ENCODINGS` (mesmo JSON usado na ingestão),
`OLX_GOLD`, `OLX_SPLIT`, `OLX_LABELS` ou `OLX_GROUPS`. O gabarito
padrão é `$OLX_BASE/treino/respostas_treino.csv`. Se o snapshot divergir,
consulte primeiro o diagnóstico. Reconstrua somente diante de
incompatibilidade comprovada, em outro arquivo, preservando o anterior.

Se o split congelado anterior existir e passar na verificação, o script
o preserva. Quando falta agrupamento, o comando gera `id-grupo.csv`
privado com IDs e grupos em branco. Preencha **um mapa revisado**, incluindo
pedidos correlatos e paráfrases, ou aponte para os rótulos agrupados
preexistentes. Repita `retomar`. O congelador do Pacote 0 une duplicatas
normalizadas por transitividade, conserva os grupos e busca aproximadamente
120/80 com as três classes. A reserva é interna e teve exposição histórica
na auditoria. As 7.800 solicitações ficam fora da formação dos grupos e da
avaliação.

### Revisão independente e etapas de decisão

Para cada linha de `autorizacoes-FASE.rascunho.csv`, use o ID somente para
localizar o pedido e a decisão a revisar. Identifique o remetente por
metadados confiáveis do canal e pelo cadastro. Consulte o protocolo e a via
no arquivo e nas evidências de origem, confira o centro explícito ou o
fallback R1 e aplique RN01/RN02. Use a evidência cadastrada e financeira
para dar o veredito. A autorização do pipeline e o rótulo são apenas
referências da comparação. Se a evidência for insuficiente, mantenha
`indeterminada`. Salve o CSV revisado como `autorizacoes-FASE.csv` no
diretório da execução 2B. Seu cabeçalho é
`Id_pedido,Protocolo,autorizacao`, e a revisão vale para a mesma fase e via.

```bash
bash scripts/retomar_pacote2b.sh autorizar desenvolvimento
```

Cada contagem `permitida`, `negada` e `indeterminada` tem como denominador
todos os envios efetivos da fase. Os pares sem anotação entram em
`indeterminada` e também em `nao_verificada`, um subconjunto, enquanto
a indeterminação expressa decorrente de revisão permanece na categoria
`indeterminada`. Protocolo e arquivo corretos têm como denominador os
envios dos pedidos cujo gabarito também indica envio. Um envio correto e
independentemente autorizado exige ação, protocolo, arquivo e veredito
permitido. O relatório apresenta contagens com zero explícito e matriz de
confusão. Nenhuma taxa da reserva é estimativa de generalização cega.

O congelamento da configuração e a reserva são comandos independentes.
Execute após revisar o desenvolvimento e resolver as pendências materiais.
A reserva exige manifesto de configuração compatível. Se desejar uma
medição nova com fila vazia e configuração congelada, use `medir`.

```bash
bash scripts/retomar_pacote2b.sh congelar
bash scripts/retomar_pacote2b.sh reserva
# Opcional, após congelar
bash scripts/retomar_pacote2b.sh medir
```

Envie somente agregados revisados de `relatorios-revisar`, como
`preflight.json`, `reconciliacao.json`, `particao.json`, `amostra.json`,
`desenvolvimento.json`, relatórios sanitizados de autorização e de
desempenho. Retire células pequenas se puderem individualizar pedidos.
Arquivos de revisão, originais, hashes individuais de origens, bancos,
rótulos, logs, timestamps e checkpoints ficam na conta pessoal. Para
esclarecer bloqueios, compartilhe apenas cabeçalhos ou descrições estruturais
e contagens sanitizadas.

## Verificação e gates

Python 3.14.11 via `uv sync --locked --offline` em ambiente novo, 189
testes aprovados, Ruff e formatação aprovados. O script de retomada passou
na validação sintática do Bash. A correção pontual do EML acrescentou duas
regressões, totalizando 191 testes aprovados. Ruff e formatação passaram
novamente.

As regressões sintéticas cobrem os três canais, transições de fuso,
mudanças de dia, mês e ano, IDs e conflitos, gabarito, complemento, segurança
das métricas, diagnóstico acumulado e reuso seguro do snapshot. A suíte
D27 mantém agrupamento, exportação oficial, negativas de autorização,
interrupção, repetição e retomada. O ajuste em testes antigos substitui a
expectativa de rejeitar CSV válido sem fuso e alinha a expectativa de ano
contextual à regra já utilizada pelo verificador. O teste de avaliação de
um pedido continua medindo um pedido, com uma fixture que fornece as 200
linhas exigidas do gabarito.

| Gate | Estado |
| --- | --- |
| G1 | Leitura e compatibilidade do snapshot exercitadas em fixtures. Preflight e reconciliação oficial pendentes. |
| G2 | Testes críticos sintéticos preservados. Verificação independente privada dos envios pendente. |
| G3 | Pipeline integrado anteriormente observado no Pacote 2. Validação real com o layout corrigido pendente. |
| G4 | Avaliação, congelamento e denominadores preparados. Amostra, desenvolvimento e reserva privados pendentes. |
| G5 | Contrato de exportação preservado. Complemento de 7.800 IDs verificável no preflight, sem gerar o lote. |
| G6 | Instalação pelo lockfile e suíte em DEV. Reprodutibilidade da transferência corrigida ainda a verificar na conta pessoal. |
| G7 | Pendentes revisão da entrega, privacidade e aprovação expressa antes do Pacote 3. |
