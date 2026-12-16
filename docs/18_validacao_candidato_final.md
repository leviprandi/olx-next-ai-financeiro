# Validação do candidato final

No Terminal privado do candidato, a partir da worktree, com Python 3.14.11, `uv` e `jq`.

```bash
bash scripts/validar_candidato_final.sh
```

O comando executa `uv sync --locked`, Pytest completo, Ruff check e format, comparação dos caches,
avaliação rápida e replay ponta a ponta. Por padrão, lê os caminhos do handoff em
`$HOME/.local/state/olx-execucao-final`. Use `OLX_ESTADO_PRIVADO` para mudar a raiz e `SNAPSHOT` para
indicar o arquivo de snapshot. Cada execução escreve em um diretório privado novo, cujo caminho
é impresso pelo script.

## Recuperação e replay

A comparação preserva a ordem dos arrays e todos os campos salvo `duration_ms`. Em caso de
divergência, compare localmente os dois arquivos `cache-*.normalizado.json` que o script gravou.
Investigue mudanças em candidatos, fatos, vias, lacunas, conflitos e cobertura antes de aceitar a
otimização. O avaliador rápido usa o cache anterior como referência. O replay roda a recuperação
da worktree com as interpretações gravadas. Compare as decisões de `fast.json` e `replay.json`
para os mesmos checkpoints, incluindo protocolo, arquivo e autorização. O handoff anterior cobriu
197 checkpoints. Os diagnósticos completos ficam em `fast.log` e `replay.log`.

## Avaliação contingencial dos 200

Após aprovação do candidato, acrescente `--avaliar-200` ao mesmo comando. Defina `ROOT` para a base,
`GOLD` para o gabarito, `LIVRO` para o livro existente e `CRED` para o arquivo dedicado da credencial
com modo `600`. Exporte essas variáveis no Terminal privado.

```bash
bash scripts/validar_candidato_final.sh --avaliar-200
```

A avaliação começa quando as verificações anteriores passam. O script usa quatro workers, um
checkpoint novo e o livro informado. O relatório `saida/avaliacao-avaliar-200.json` contém estado,
matriz de confusão, vazão, p50, p95 e contabilidade. Confira 200 pedidos completos, zero retenções
abertas, uso conciliado e `investigacao_complementar` igual a `false`. Os rótulos dos 200 já haviam
sido expostos no desenvolvimento.

## Conferência independente

Confronte protocolo e nome de arquivo de cada envio com o gabarito e com a via original. Use
`centros_de_custo.xlsx` para conferir solicitante, centro e área. Aplique a regra de folha para
`CC-RH-02` e a regra da área dona nos demais casos. Use o centro padrão do fornecedor apenas quando
a via sustenta ausência ou vazio original. Registre o parecer em um CSV privado com cabeçalho
`Id_pedido,Protocolo,autorizacao` e valor `permitida`, `negada` ou `indeterminada`.

Se `AUTH` apontar para esse CSV durante a avaliação, o script valida as predições e calcula os
agregados independentes na mesma execução. Se o CSV estiver pendente, defina `RESULTADOS` com o
diretório impresso e rode a conferência sobre as predições gravadas.

```bash
RESULTADOS=/caminho/impresso AUTH=/caminho/pareceres.csv GOLD=/caminho/gabarito.csv \
  bash scripts/validar_candidato_final.sh --conferir
```

O modo `--conferir` é offline e retorna erro para envio incompatível com o gabarito ou autorização
negada, indeterminada ou ausente. A liberação dos 7.800 pertence ao candidato. Compartilhe apenas
agregados revisados.

## Lote oficial após a liberação

Se o candidato aprovar o mesmo perfil contingencial, use o `RESULTADOS` da avaliação conferida e o
mesmo `SNAPSHOT`, `ROOT`, `GOLD`, `LIVRO` e `CRED`. A fase oficial processa o complemento dos 200.

```bash
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado oficial \
  --root "$ROOT" --db "$SNAPSHOT" --gold "$GOLD" --livro "$LIVRO" \
  --execucao "$RESULTADOS/exec-7800-contingencial.db" --saida "$RESULTADOS/saida" \
  --privacidade-confirmada --avaliacao-conferida --sem-investigacao-llm 3<"$CRED"
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado validar \
  --root "$ROOT" --db "$SNAPSHOT" --gold "$GOLD" \
  --execucao "$RESULTADOS/exec-7800-contingencial.db" --saida "$RESULTADOS/saida" \
  --csv "$RESULTADOS/saida/predicoes-oficial.csv"
```

Com 7.800 linhas e IDs únicos validados, entregue o arquivo revisado como `predicoes.csv`.

## Prazo e entrega parcial

A vazão sem investigação complementar foi estimada no handoff, mas não medida: cerca de 1 pedido
por segundo com quatro workers. A interpretação leva cerca de 3,4 s e a recuperação cerca de 0,6 s.
Nesse ritmo, os 7.800 pedidos levariam de 2 a 2,5 h. Com menos de uma hora até o prazo, o lote
oficial não termina. A vazão real fica em `desempenho`, no relatório de cada fase.

Para interromper o lote oficial no prazo, pressione Ctrl-C uma vez. O runner conclui os pedidos
em voo e grava os checkpoints. Desde esta revisão, `execute_batch` registra a causa `interrompido`
com estado `INCOMPLETO`. Também grava `avaliacao-oficial.json` e exporta somente
`predicoes-oficial.PARCIAL.csv` com o manifesto lateral, sem gerar o nome do lote final. O mesmo
comando com o mesmo `--execucao` retoma a fila sem reenviar pedidos concluídos. Entregue o arquivo
parcial com o nome e a contagem reais. Declare que as linhas ausentes não foram processadas e não
as preencha.

Se o processo terminar sem o Ctrl-C (terminal fechado ou `kill`), exporte o parcial sem provedor
e sem credencial. A fase `exportar-parcial` lê os checkpoints do `--execucao` e exige a mesma
configuração. Ela recusa a exportação enquanto o lote ainda segura o lock. O manifesto
`.PARCIAL.csv.manifesto.json` traz as linhas concluídas e as contagens por estado: concluídos,
pendentes, falhos e retidos.

```bash
PYTHONPATH=src:. uv run --locked python -m evaluation.lote_privado exportar-parcial \
  --root "$ROOT" --db "$SNAPSHOT" --gold "$GOLD" \
  --execucao "$RESULTADOS/exec-7800-contingencial.db" --saida "$RESULTADOS/saida-parcial" \
  --sem-investigacao-llm
```

## Inclusão do CSV no repositório

O `.gitignore` bloqueia todo CSV, com exceção explícita só para `entrega/predicoes.csv` e
`entrega/predicoes-oficial.PARCIAL.csv`. O CSV entra no repositório apenas pelo inspetor, que
confere:

- as seis colunas e as células seguras do contrato;
- IDs únicos, todos do lote oficial e nenhum dos 200 rotulados;
- o manifesto do parcial;
- a ausência de e-mails, sequências longas de dígitos, termos bancários e nomes de solicitantes
  nos textos públicos.

Se o CSV for recusado, nada é copiado.

```bash
PYTHONPATH=src:. uv run --locked python scripts/preparar_entrega.py \
  "$RESULTADOS/saida/predicoes-oficial.PARCIAL.csv" "$ROOT" "$SNAPSHOT" "$GOLD"
```
