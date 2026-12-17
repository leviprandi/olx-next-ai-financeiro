# OLX Next AI Financeiro

Agente para classificar pedidos de comprovantes de pagamento. O modelo interpreta o pedido e pode
investigar evidências adicionais. O backend resolve identidade, consulta o snapshot financeiro,
verifica candidatos e vias, autoriza e decide entre `enviar`, `pedir_informacao` e `escalar`.
O lote gera predições e rascunhos de resposta. Escalonamentos encaminham casos ao Financeiro.

## Resultados

Os resultados abaixo foram medidos nos 200 pedidos rotulados. Esses pedidos orientaram o
desenvolvimento, então a avaliação não é cega.

- O acerto da ação passou de 38,5% para 68,5%.
- Houve 46 envios, todos com protocolo e arquivo corretos. As autorizações foram confirmadas por
  conferência independente, sem nenhum envio indevido.
- A vazão foi de 27,38 pedidos/min, 3,28 vezes a da primeira avaliação integrada. O custo foi de
  US$ 0,0230 para os 200 pedidos.
- A suíte tem 793 testes automatizados aprovados.
- O CSV entregue cobre 380 dos 7.800 pedidos oficiais (4,87%).

Detalhes em [entrega final](docs/19_entrega_final.md).

Resultados complementares: depois da entrega original, o processamento dos 7.800 pedidos
oficiais foi concluído. O CSV completo está em `entrega/predicoes.csv`. A distribuição das
decisões não é medida de acerto, porque esses pedidos não têm gabarito. Detalhes em
[resultados complementares](docs/20_resultados_complementares.md).

## Reprodução

Use Python 3.14.11 e o lockfile do projeto.

```bash
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
```

`src/olx_finance/` contém ingestão e recuperação, interpretação, política e execução persistente.
`tests/` contém os testes e fixtures sintéticas. `evaluation/` contém os comandos de avaliação e
lote. `scripts/` contém os roteiros de reprodução. `docs/` reúne decisões, regras e registros.

Em operação privada, siga o [roteiro de validação e replay](docs/18_validacao_candidato_final.md) e
o [procedimento de operação](docs/15_liberacao_operacional_v13.md). Por padrão o lote usa investigação
complementar quando indicada. O candidato pode aprovar `--sem-investigacao-llm` como contingência.
O perfil é gravado na identidade do checkpoint e na auditoria. A interpretação por LLM, as buscas
obrigatórias e a política de decisão seguem ativas com quatro workers.

## Entregáveis

| Item | Referência |
| --- | --- |
| README | Este arquivo. |
| Estrutura de diretórios | Reprodução, acima. |
| Arquitetura e intervenção humana | [Decisões arquiteturais](docs/05_decisoes_arquiteturais.md) e [regras de negócio](docs/03_regras_negocio.md). |
| Testes | `tests/` e comandos de reprodução acima. |
| Qualidade dos dados | [Correção financeira](docs/14_pacote_2c_correcao_financeira.md) e [validação do candidato](docs/18_validacao_candidato_final.md). As métricas desta versão dependem do replay privado. |
| Predições | `entrega/`, com o CSV inspecionado e o manifesto. A cobertura e a limitação estão na [entrega final](docs/19_entrega_final.md). |
| Entrega final | [Estado, métricas e limitações](docs/19_entrega_final.md). |
| Resultados complementares | [Conclusão posterior do lote oficial](docs/20_resultados_complementares.md), com o CSV completo em `entrega/predicoes.csv`. |
| Registro de IA | [Registro de uso de IA](docs/08_registro_uso_ia.md). |
| Custos | [Experimentos](docs/06_experimentos.md) e o relatório com contabilidade conciliada da avaliação privada desta versão. |
