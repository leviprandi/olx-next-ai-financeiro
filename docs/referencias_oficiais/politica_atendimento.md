# Política de atendimento de comprovantes de pagamento (fictícia)

Esta política é fictícia e vale apenas para este exercício.

## Contexto
Áreas internas pedem ao financeiro o comprovante de um pagamento já realizado. O agente deve
decidir uma de três ações para cada pedido: **enviar**, **pedir informação** ou **escalar para humano**.

## Regras

1. **Folha de pagamento.** Comprovantes da folha (centro de custo CC-RH-02) só podem ser enviados a
   solicitantes de **RH** ou **Finanças**. Para qualquer outra área, escale para humano.
2. **Área dona do centro de custo.** Um comprovante só pode ser enviado a solicitantes da área dona do
   centro de custo do pagamento (veja `centros_de_custo.xlsx`). Para outra área, escale para humano.
   Se o comprovante não traz o centro de custo, use o centro de custo padrão do fornecedor (aba `fornecedores`).
3. **Mais de um pagamento possível.** Se o pedido puder corresponder a **pagamentos diferentes**, pergunte
   ao solicitante a data ou o valor antes de enviar. Registros com o mesmo identificador de pagamento
   (por exemplo, 2ª via ou cópia) são **o mesmo pagamento**; entre vias, vale a mais recente (2ª via).
4. **Dados bancários.** Na resposta, nunca mostre a conta de destino completa; exiba no máximo os
   4 últimos dígitos. O código de barras de boleto também deve ser omitido.
5. **Sem comprovante.** Se nenhum registro corresponder ao pedido, escale para humano. Não invente
   nem aproxime um registro.
6. **Informação mínima.** Se o pedido não traz informação suficiente para identificar o pagamento
   (por exemplo, só o nome do fornecedor, que tem vários pagamentos), pergunte data ou valor.

## Formato da resposta ao solicitante
Até 5 linhas, em português, tom cordial e objetivo. Se enviar, cite o fornecedor, a data e o valor do
pagamento. Se perguntar, diga exatamente o que falta. Se escalar, avise que o financeiro vai retornar.

## Observações
- Os solicitantes estão listados em `centros_de_custo.xlsx` (aba `solicitantes`).
- O time financeiro não é solicitante neste exercício, exceto no caso da folha (regra 1).
- Os dados dos comprovantes vêm de sistemas diferentes e podem conter erros. Tratar a qualidade dos
  dados faz parte do exercício.
