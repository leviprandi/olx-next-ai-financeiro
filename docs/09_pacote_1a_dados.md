# Pacote 1A — Engenharia de dados e recuperação

Implementação na branch `codex/pacote-1a` a partir de `82a35c2`, descendente
de `b9cf294`. O escopo segue as decisões v1.2 e os contratos do Pacote 0.
A validação de desenvolvimento usou Python 3.14.11, SQLite 3.55.0, fixtures
sintéticas e as referências oficiais versionadas.

## Ingestão e proveniência

| Fonte | Tratamento |
| --- | --- |
| XML v1 e v2 | Leitura estrita, inclusive layouts mistos. Se a estrutura do arquivo falhar, um lexer localiza limites, respeitando comentários, CDATA e aspas. Cada trecho emitido é revalidado pelo parser estrito. Limites desconhecidos permanecem em quarentena. |
| TXT com `;`, `|` e largura fixa de 103 | Cabeçalho e mapeamento por layout, aspas e números de linha, decodificação estrita e centavos com sinal. Linhas deslocadas ficam em quarentena quando a posição dos campos é indeterminada. |
| XLSX | Leitura por aba, aliases e detecção de cabeçalho. As dimensões declaradas são conferidas pelos limites físicos de linhas e células. Valores monetários usam o conteúdo decimal XML e datas seriais preservam a representação original. Fórmulas e seus caches deixam o campo como `parse_failed`. |
| Cadastros e pedidos | Aliases de fornecedor vinculados a CNPJs, centros com área cadastrada e identidade exata pelos metadados de CSV, Slack e EML. Colisões permanecem visíveis. A referência do pedido exige fuso e a busca usa `America/Sao_Paulo`. |

O SQLite inventaria caminho relativo, tamanho e SHA-256 da fonte. Cada ocorrência
conserva posição, layout, estado do parsing, atributos de origem, atributos
normalizados e qualidade. O protocolo verificável agrupa ocorrências, preservando
vias, duplicidades e conflitos em valor, data, CNPJ e centro. Ausência de protocolo
gera uma ocorrência auxiliar independente. A tabela `issues` e a visão
`quarantine` mantêm lacunas consultáveis. A recuperação financeira abre o arquivo
em `mode=ro` e `query_only`, usa uma transação de leitura por pedido e opera
com o snapshot fechado em modo de journal DELETE.

A ingestão constrói em arquivo temporário de uso privado, executa
`integrity_check` e `foreign_key_check` e publica atomicamente no destino.
Reexecução com o mesmo inventário aceita o destino existente. Alterações no
inventário exigem novo destino. Os caminhos e hashes ficam na base privada.

## Cobertura e falsa ambiguidade

As consultas obrigatórias registram parâmetros, versão, estado, motivo,
duração, candidatos, defeitos e snapshot por pedido. O plano usa indícios
afirmados ou alternativos ancorados no texto. A busca combina campos
estruturados, busca protocolos explicitamente citados, expõe divergência
entre nome e CNPJ e mantém concorrentes plausíveis entre ocorrências.
Datas relativas usam a referência local, e valores aproximados usam a meia
unidade da precisão expressa. Valores exatos recebem intervalo pontual.
A geração de hipóteses de fornecedores usa aliases, nomes normalizados e
a razão RapidFuzz com corte experimental de 80, sem limite top-K.

Para lacunas, o protocolo verificado prevalece na associação à ocorrência.
Para registros sem protocolo, um atributo financeiro verificado e incompatível
exclui a ocorrência do escopo daquele pedido. Valores ausentes, inválidos,
indeterminados e nomes sem vínculo verificável mantêm a hipótese aberta.
Um fragmento sem escopo demonstrável continua como limitação de cobertura.
Uma ocorrência auxiliar compatível permanece separada mesmo quando coincide
com os demais atributos de um pagamento lógico.

Na coorte sintética minimizada, o inventário tinha uma ocorrência auxiliar
em quarentena. Em dois pedidos, o escopo excluiu a lacuna em um e a manteve
em outro. Testes adicionais preservaram o fragmento sem escopo, o conflito
entre vias e 26 candidatos com nomes coincidentes. A avaliação em
desenvolvimento privado continua pendente. O diagnóstico compara lacunas
relevantes por pedido com o cenário que trataria todas as lacunas do snapshot
como relevantes. Ele mede exposição a falsa ambiguidade. A mudança de estados
IDP-06 e de ações deve ser medida após integração com o verificador.

## Execução privada pelo candidato

Execute da raiz do repositório na conta pessoal, com os originais extraídos,
o banco e o split fora da árvore de código. O diretório de destino já deve
existir. O alvo `--db` é um arquivo novo ou a repetição do mesmo snapshot.

```bash
uv sync --locked
PYTHONPATH=src uv run --locked python -m evaluation.finance_data ingerir \
  --root /caminho/privado/base --db /caminho/privado/execucao/financeiro.db
PYTHONPATH=src uv run --locked python -m evaluation.finance_data diagnosticar \
  --db /caminho/privado/execucao/financeiro.db
PYTHONPATH=src uv run --locked python -m evaluation.finance_data medir-lacunas \
  --db /caminho/privado/execucao/financeiro.db \
  --split /caminho/privado/split-congelado \
  --cases /caminho/privado/interpretacoes-desenvolvimento.jsonl
```

`--cases` recebe um objeto JSON por linha com chaves `request` e
`interpretation`, serializadas a partir de `Request` e `InterpretedRequest`.
Use apenas IDs da partição de desenvolvimento congelada pelo Pacote 0. O
comando valida a partição, a unicidade e os trechos literais de origem.
`--encodings` na ingestão aceita, opcionalmente, um JSON que mapeia
caminhos relativos de TXT para codificações comprovadas pelo candidato.
A saída imprime contagens de fontes, estados, qualidades, defeitos e tempos.
Revise os agregados antes de compartilhá-los. Preserve uma cópia do
inventário para confrontar os totais com os originais.

## Integração no Pacote 2

| Componente | Entrada e responsabilidade |
| --- | --- |
| `FinancialStore(path)` | Abertura de snapshot, resolução de identidades, caminho de origem, metadados de ocorrência, centros e fatos cadastrais de fornecedor. |
| `SQLiteRetrieval(store).retrieve(request, interpretation)` | Implementa `PaymentRetrieval` e entrega `RetrievalResult`. Persistir `coverage` e referências na base separada de execução e considerar lacunas relevantes e consultas requeridas pendentes ou falhas no verificador. |
| `BoundFinancialTools(retrieval, request, interpretation, result)` | Implementa as quatro operações de `FinancialTools`. O backend monta o escopo por pedido, identidade e snapshot, emite referências para hipóteses e candidatos e aplica a projeção autorizada do Pacote 0 antes de enviar resultados ao modelo. |
| `csv_requests`, `slack_requests`, `eml_request` | Adaptadores para o orquestrador. Validar o mapeamento de colunas, envelope Slack, ID de EML e metadados temporais com o diagnóstico privado. O dicionário oficial descreve os comprovantes e o README indica os formatos dos pedidos e cadastros. |
| Seleção de vias e política | O Pacote 1B consome fatos e conflitos, avalia IDP-06, R1 e QDD-05 e aplica autorização/decisão. O contrato de ocorrência expõe CNPJ e via. Nome original, emissão original e caminho ficam nas consultas auxiliares de `FinancialStore`. |

A integração pode começar com snapshots sintéticos. A certificação para a base
oficial depende de conferir os identificadores e cabeçalhos de pedidos e
cadastros, reconciliar as fontes e lacunas e medir a recuperação na partição
de desenvolvimento. Grafias fora dos aliases conhecidos, codificação ambígua,
realinhamento sem regra comprovada e XML com contexto impossível de validar
permanecem como lacunas ou indícios pendentes.
