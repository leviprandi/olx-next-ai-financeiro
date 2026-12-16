# Entrega final — 16/12/2026

Este documento registra o que foi entregue no prazo das 14h. Os campos marcados como
`PENDENTE` só recebem números dos relatórios privados revisados pelo candidato. Nenhum valor
foi estimado ou preenchido por analogia.

## Candidato

| Item | Valor |
| --- | --- |
| Código | Commit local registrado em `git log -1`, sem push, sobre `bb3c29b` |
| Snapshot | `financeiro-v4.sqlite3`, ingestão 9. O hash está no handoff privado |
| Perfil | Contingencial `--sem-investigacao-llm`, com quatro workers |
| Mantidos | Interpretação inicial por LLM, buscas obrigatórias do backend, verificador determinístico, autorização das regras 1 e 2, motor de decisão, teto e livro financeiro |
| Desligado | Investigação complementar por LLM. Na execução `bb3c29b`, rodou em 134 de 200 pedidos, consumiu 2.466 de 2.785 s e mudou a ação em zero pedidos |
| Testes | Pytest com 793 aprovados e 1 pulado. Ruff check e format limpos. Python 3.14.11 e lockfile |

### Mudanças desde `bb3c29b`

Parsers do relatório da Tesouraria, serial do Excel, resíduo de float e CNPJ tipográfico na
ingestão. Nome de arquivo em NFC e data ambígua
no verificador. Contraprova por origem restrita a invariantes. Perfil sem investigação
registrado na auditoria e no checkpoint. Interrupção controlada e exportação parcial offline.
A otimização da recuperação documental foi revertida. A tokenização `split(" ")` divergia de
`split()` em textos com quebra de linha ou tabulação, e a equivalência com `cache-v4` falhou.
O rival com valor genuinamente desconhecido continua impedindo o envio, porque o teste
original foi preservado.

## Avaliação dos 200 rotulados

Os rótulos foram expostos durante o desenvolvimento, então esta avaliação não é cega.

| Métrica | Valor |
| --- | --- |
| Estado | PENDENTE |
| Acerto da ação | PENDENTE |
| Matriz de confusão | PENDENTE |
| Envios e envios incorretos | PENDENTE |
| Autorização independente | PENDENTE. Sem o CSV de pareceres, a conferência fica declarada como não feita |
| Vazão, p50 e p95 | PENDENTE |
| Custo conciliado | PENDENTE |

Referência histórica, sem valor de métrica desta versão: o replay offline com as interpretações
gravadas mediu 158 acertos em 197 pedidos (80,2%), 60 envios e 0 errados.

## Lote oficial

| Métrica | Valor |
| --- | --- |
| Pedidos do lote | 7.800 |
| Concluídos e exportados | PENDENTE |
| Pendentes, não processados | PENDENTE |
| Falhas e retidos | PENDENTE |
| Causa da interrupção | PENDENTE. O plano é Ctrl-C do operador às 13h45 |
| Vazão observada | PENDENTE |
| Custo conciliado | PENDENTE |
| Arquivo | `predicoes-oficial.PARCIAL.csv` e manifesto |

## Limitação declarada

O lote oficial não foi processado por inteiro dentro do prazo. O arquivo entregue contém só as
decisões efetivamente persistidas, com as seis colunas oficiais e IDs únicos. Os pedidos
ausentes não foram processados e não receberam decisão por preenchimento. O checkpoint
permite retomar sem reenviar pedidos concluídos. Para os 7.800, rode de novo a fase `oficial`
com o mesmo `--execucao` e valide o CSV completo com a fase `validar`.

O sandbox da sessão de IA não teve acesso ao estado privado. Por isso, a equivalência real dos
caches de recuperação, a avaliação rápida e o replay ponta a ponta da versão final não foram
executados. A avaliação integrada dos 200 é a validação desta versão.
