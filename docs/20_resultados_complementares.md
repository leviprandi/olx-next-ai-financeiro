# Resultados complementares — lote oficial completo

Este documento registra a conclusão do processamento do lote oficial depois da entrega
original. A [entrega final](19_entrega_final.md) continua sendo o registro da entrega feita
no prazo: 380 de 7.800 pedidos, com o arquivo `entrega/predicoes-oficial.PARCIAL.csv` e o
manifesto dele. Nada daquela entrega foi alterado aqui.

## 1. Resumo

O lote oficial dos 7.800 pedidos foi concluído retomando o mesmo checkpoint, com o mesmo agente,
as mesmas regras e a mesma configuração de execução. O CSV completo foi validado pelo inspetor
de entrega e está em `entrega/predicoes.csv`.

| Lote oficial — resultado complementar | Resultado |
| --- | --- |
| Pedidos processados | 7.800 |
| IDs únicos no CSV | 7.800 |
| Validação do CSV | Válido: seis colunas do contrato, IDs únicos, conjunto exato do lote oficial |
| Concluídos sem falha técnica | 7.721 |
| Falhas técnicas | 79 |
| Retenções abertas | 0 |

## 2. Distribuição das decisões

| Ação | Pedidos | Participação |
| --- | ---: | ---: |
| Enviar | 1.661 | 21,3% |
| Pedir informação | 3.305 | 42,4% |
| Escalar | 2.834 | 36,3% |
| Total | 7.800 | 100% |

As 79 falhas técnicas estão entre os 2.834 escalonamentos. Por desenho, um pedido com falha
técnica é escalado ao Financeiro sem protocolo nem arquivo, e nunca recebe envio.

**Esta distribuição não é acurácia.** Os 7.800 pedidos oficiais não têm gabarito, e a conclusão
do processamento mede apenas a operação. A única medida de acerto do projeto continua sendo a
dos 200 rotulados, descrita na [entrega final](19_entrega_final.md), com as mesmas limitações:
aqueles pedidos orientaram o desenvolvimento e a avaliação não é cega.

## 3. Operação

- **Retomada do checkpoint.** O processamento continuou a partir do checkpoint da entrega
  original, sem reprocessamento dos pedidos anteriormente concluídos. A retomada foi feita em
  grupos de dois pedidos.
- **Checkpoints e configuração.** Os checkpoints existentes foram preservados e complementados
  pela retomada, sem alteração da configuração congelada. O agente, as regras de negócio e as
  regras financeiras não foram modificados.
- **Pedidos retidos.** Cinco pedidos ficaram retidos para conciliação. Cada um teve uma nova
  tentativa expressamente autorizada pelo operador, registrada com evidência pelo procedimento
  de conciliação (`operacao_lote conciliar`). Ao final, não restou nenhuma retenção aberta.
- **Exportação.** A exportação completa só é permitida sem suspensão, sem retenções abertas e
  com o conjunto exato de IDs do lote. As três condições foram atendidas.

Tempo e vazão não são apresentados para o lote completo. A execução foi distribuída em várias
retomadas, e os números de uma rodada isolada não representam o lote inteiro.

## 4. Contabilidade

| Livro financeiro e conta do provedor | Valor |
| --- | --- |
| Custo liquidado no livro | US$ 1,088707249 |
| Uso remoto informado pela conta do provedor | US$ 1,088408076 |
| Custo incremental contabilizado do lote | Aproximadamente US$ 0,8934 |
| Reservas financeiras abertas | 23, somando US$ 4,8375808 pelo valor de pior caso |
| Teto interno do livro | US$ 7, preservado |

O custo liquidado no livro está US$ 0,000299 acima do uso remoto informado pelo provedor.

As 23 reservas abertas correspondem a chamadas cuja cobrança não foi liquidada no livro. Elas
foram integralmente preservadas, cada uma pelo valor de pior caso de uma chamada de
interpretação. O livro não libera reservas automaticamente: elas continuam ocupando margem
do teto até uma conciliação. Este documento não afirma se essas chamadas foram ou não cobradas
pelo provedor. A soma do custo liquidado com as reservas abertas fica abaixo do teto interno.

## 5. Arquivos

| Arquivo | Conteúdo |
| --- | --- |
| `entrega/predicoes.csv` | Lote oficial completo, 7.800 predições, validado pelo inspetor de entrega |
| `entrega/predicoes-oficial.PARCIAL.csv` e manifesto | Entrega original, 380 de 7.800, preservada como registro |

O CSV completo passou pelo mesmo inspetor da entrega original (`scripts/preparar_entrega.py`).
Ele confere o contrato de seis colunas, exige exatamente os pedidos oficiais, recusa pedidos
rotulados e varre o texto público em busca de e-mails, sequências longas de dígitos fora de
protocolo ou CNPJ, termos bancários e nomes de solicitantes.
