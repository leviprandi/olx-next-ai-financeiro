# Base sintética: comprovantes de pagamento

Todos os dados são **fictícios**: fornecedores, CNPJs (prefixo 99, inválidos), contas, valores,
pessoas e e-mails (domínio .example). Qualquer semelhança com dados reais é coincidência.

## O que há aqui

| Pasta ou arquivo | Conteúdo | Formatos |
| --- | --- | --- |
| `comprovantes/xml/` | Registros de comprovantes de pagamento, em 100 arquivos | XML |
| `comprovantes/txt/` | Registros de comprovantes de pagamento, em 50 arquivos | TXT |
| `comprovantes/excel/` | Registros de comprovantes de pagamento, em 25 arquivos | XLSX |
| `pedidos/pedidos.csv` | 3.000 pedidos | CSV |
| `pedidos/slack_export.json` | 3.000 pedidos, exportação de canal do Slack | JSON |
| `pedidos/emails/` | 2.000 pedidos, um e-mail por arquivo | .eml |
| `centros_de_custo.xlsx` | Centros de custo e área dona, cadastro de fornecedores e solicitantes | XLSX |
| `politica_atendimento.md` | Política de atendimento com 6 regras | Markdown |
| `dicionario_layouts.md` | Layouts esperados dos XML, TXT e Excel | Markdown |
| `treino/respostas_treino.csv` | Resposta correta de 200 dos 8.000 pedidos, para desenvolver e testar | CSV |

No total são **150.000 registros de comprovantes** nas três origens e **8.000 pedidos**.

## Avisos
- Os registros vêm de sistemas diferentes e **contêm erros de qualidade de dados**, como em um ambiente real.
- Os nomes dos arquivos não dizem o que há dentro deles.
- Todos os 8.000 pedidos devem ser processados. As respostas dos outros 7.800 não são fornecidas.
- O arquivo de resposta (`predicoes.csv`) deve trazer, para cada pedido, as colunas `id_pedido`, `acao`
  (`enviar`, `pedir_informacao` ou `escalar`), `protocolo` do pagamento escolhido e `arquivo` de onde veio o
  registro (quando houver), mais a justificativa e a resposta rascunho.
- Não republique esta base no seu repositório público. Diga no README onde ela deve ser colocada.
