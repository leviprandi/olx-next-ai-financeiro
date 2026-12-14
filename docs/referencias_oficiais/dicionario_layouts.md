# Dicionário de layouts (comprovantes)

Os comprovantes vêm de três origens. Os layouts abaixo descrevem a estrutura esperada de cada uma.
Nenhuma origem é perfeita: os arquivos reais podem fugir do layout.

## XML (`comprovantes/xml/`, 100 arquivos)
Dois layouts, às vezes no mesmo arquivo:

- **v1:** `<pagamento>` com `protocolo`, `dataPagamento`, `valor`, `tipo`, `favorecido` (`nome`, `cnpj`),
  `contaDestino` (banco, agência, conta) ou `codigoBarras`, `centroCusto`, `descricao`, `autenticacao`.
  Segunda via: elemento `segundaVia`.
- **v2:** `<Registro>` com atributos `protocolo`, `data`, `vlr`, `forma` e, na 2ª via, `via="2"` e `emitido`;
  filhos `Fav` (cnpj e nome), `CC`, `Conta` ou `CodBarras`, `Obs`.

## TXT (`comprovantes/txt/`, 50 arquivos)
Três layouts:

- **Delimitado por `;` com cabeçalho:** `protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via`.
- **Delimitado por `|` sem cabeçalho:** `data|favorecido|cnpj|valor|forma|centro_custo|protocolo|via|conta_destino`.
- **Largura fixa (103 caracteres):** data AAAAMMDD (8), valor em centavos (13), CNPJ só dígitos (14),
  favorecido em maiúsculas sem acento (40), centro de custo (10), protocolo sem hífens (14),
  forma PIX/TED/BOL (3), via (1).

Alguns arquivos usam codificação diferente de UTF-8.

## Excel (`comprovantes/excel/`, 25 arquivos)
Planilhas de várias abas, geradas por pessoas e por sistemas. Há 9 colunas por registro: protocolo, data,
valor, favorecido, CNPJ, centro de custo, forma, conta de destino e via, mas nomes, ordem e posição do
cabeçalho variam entre arquivos e abas.

## Campos
- **protocolo:** identificador do pagamento (`PAG-2026-NNNNNN`).
- **via:** 1 para o comprovante original, 2 para uma segunda via.
- **conta de destino:** banco/agência/conta, ou código de barras no caso de boleto.
