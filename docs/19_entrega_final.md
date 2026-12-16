# Entrega final — OLX Next AI Financeiro

## 1. Resumo executivo

A solução automatiza o atendimento a pedidos de comprovantes de pagamento. Para cada pedido, ela
decide entre enviar o comprovante, pedir informação ao solicitante ou escalar ao Financeiro, e
redige a resposta. O princípio do projeto é que um envio indevido custa mais do que um
atendimento manual. Por isso, o modelo de linguagem interpreta o pedido, mas a decisão de enviar
é do backend: identidade, evidência documental e autorização precisam estar comprovadas por
regras determinísticas e auditáveis.

A versão final concentrou o esforço onde a análise mostrou a maior perda de acerto: a leitura
dos dados financeiros de origem, e não o modelo de linguagem. O mesmo diagnóstico mostrou que a
etapa de investigação complementar por LLM consumia a maior parte do tempo de processamento
sem mudar nenhuma decisão. A etapa foi desligada no perfil de produção do lote, com ganho de
vazão sem perda de controle.

Nos 200 rotulados, 46 pedidos (23%) foram resolvidos de ponta a ponta sem intervenção humana.
Nenhum desses envios teve protocolo, arquivo ou autorização incorretos. Os demais pedidos
recebem um pedido de informação dirigido ou chegam ao Financeiro já escalados com justificativa.

| Indicador da versão final | Resultado |
| --- | --- |
| Acerto da ação nos 200 rotulados | 68,5%, contra 38,6% da versão anterior |
| Envios nos 200 rotulados | 46, todos com protocolo e arquivo corretos |
| Autorizações dos envios, conferência independente | 46 de 46 permitidas; 0 negadas ou indeterminadas |
| Pedidos oficiais processados | PENDENTE de 7.800 |
| Custo conciliado | PENDENTE |

## 2. Solução desenvolvida

O fluxo de cada pedido tem cinco etapas, com responsabilidades separadas:

1. **Interpretação por LLM.** Extrai do texto livre as pistas do pagamento: fornecedor, CNPJ,
   valor, data, protocolo e centro de custo. O modelo não acessa a base e não decide.
2. **Recuperação obrigatória.** O backend consulta o snapshot financeiro e os documentos de
   origem de forma independente das ferramentas do modelo. Isso garante a mesma cobertura mínima
   para todos os pedidos.
3. **Verificação determinística.** Confronta os candidatos com as pistas e as vias documentais.
   Só considera um pagamento identificado quando ele é único e nenhum concorrente plausível
   permanece.
4. **Autorização.** Aplica as regras de negócio de solicitante, centro de custo e área dona,
   incluindo a regra específica de folha de pagamento.
5. **Decisão e resposta.** Envia apenas com identificação e autorização comprovadas. Nos demais
   casos, pede a informação que falta ou escala com a justificativa.

O lote roda com quatro workers e checkpoints persistentes. Ele tem um teto de gasto e um livro
financeiro conciliado com a conta do provedor. A arquitetura e as regras estão em
[decisões arquiteturais](05_decisoes_arquiteturais.md) e [regras de negócio](03_regras_negocio.md).

## 3. Principais contribuições técnicas

**Diagnóstico orientado por dados.** Antes de mudar o agente, cada erro dos rotulados foi
atribuído a uma etapa do fluxo. A maior parte das falhas vinha de dados de origem mal lidos.
O modelo havia interpretado o pedido corretamente, mas o backend não encontrava o pagamento.

**Correção da ingestão financeira.** O snapshot foi reconstruído com:

- leitura dos formatos de cabeçalho do relatório da Tesouraria;
- conversão de datas seriais do Excel;
- arredondamento de resíduos de ponto flutuante em valores;
- correção tipográfica de CNPJ restrita a casos sem ambiguidade, sem inferir dígitos;
- normalização Unicode dos nomes de arquivo.

**Verificação mais precisa, sem afrouxar o critério.** Datas ambíguas entre os formatos dia/mês
e mês/dia passaram a ser refutadas só quando nenhuma das leituras é compatível. A contraprova por
origem ficou restrita a invariantes.

**Decisões rejeitadas por julgamento de risco.** Duas mudanças foram descartadas, embora
melhorassem indicadores:

- Uma regra que descartava concorrentes com valor ilegível ampliava os envios medidos, mas
  violava o invariante de que um concorrente desconhecido impede o envio. Foi rejeitada, e o
  teste que protege esse invariante foi mantido.
- Uma otimização de vazão na recuperação documental não reproduziu exatamente os resultados da
  versão de referência. Foi revertida, e a vazão ficou em segundo plano diante da equivalência.

**Perfil de execução orientado por custo-benefício.** Na execução de referência dos 200, a
investigação complementar por LLM rodou em 134 pedidos e respondeu por 2.466 dos 2.785 segundos
de processamento. Ela mudou a ação em zero pedidos. O perfil sem essa etapa mantém a
interpretação por LLM, a recuperação obrigatória, a verificação, a autorização e a decisão. O
perfil fica registrado na auditoria de cada pedido e na identidade do checkpoint.

## 4. Resultados e evidências

**Metodologia.** A versão final é avaliada nos 200 pedidos rotulados, com a mesma execução
integrada usada no lote oficial: interpretação real, recuperação, verificação e decisão. Os
rótulos foram usados no diagnóstico durante o desenvolvimento. Esta avaliação mede o
desempenho do sistema nesses casos, mas não é uma estimativa cega de generalização.

| Métrica — versão final, 200 rotulados | Resultado |
| --- | --- |
| Acerto da ação | 68,5% |
| Envios | 46, com protocolo e arquivo corretos em todos |
| Envios com protocolo ou arquivo divergente do gabarito | 0 |
| Falhas técnicas | 1, registrada como falha e sem decisão fabricada |
| Retenções e reservas financeiras em aberto | 0 e 0 |
| Autorizações, conferência independente | 46 permitidas pela regra da área dona; 0 negadas, indeterminadas ou não verificadas |
| Centro de custo dos envios | 46 explícitos na via original; nenhum por centro padrão do fornecedor |
| Matriz de confusão (enviar, pedir informação, escalar) | PENDENTE |
| Vazão, p50 e p95 por pedido | PENDENTE |
| Custo conciliado | PENDENTE |

**Linha de base.** A versão anterior, `bb3c29b`, acertou 76 de 197 pedidos com checkpoint
(38,6%) e fez 2 envios, ambos corretos. A versão final elevou o acerto para 68,5% e os envios
de 2 para 46, sem nenhum envio com protocolo ou arquivo errado. O ganho veio da correção dos
dados de origem e da verificação, sem afrouxar o critério de envio. As bases diferem em três
pedidos, porque a versão anterior tinha 197 checkpoints. Os resultados de etapas intermediárias do desenvolvimento
não são apresentados como desempenho da versão final.

| Lote oficial | Resultado |
| --- | --- |
| Pedidos do lote | 7.800 |
| Decisões entregues | PENDENTE |
| Pedidos não processados | PENDENTE |
| Falhas e retenções | PENDENTE |

**Qualidade de engenharia.** A suíte tem 793 testes aprovados e 1 pulado, com fixtures
sintéticas, Ruff sem apontamentos, Python fixado e lockfile reprodutível. A recuperação
documental é a da versão de referência, porque a otimização que divergiu dela foi revertida. Os testes cobrem o perfil de quatro
workers, a retomada sem reenvio e a exportação parcial.

## 5. Segurança e confiabilidade

- **Envio só com prova.** Identificação única, via documental e autorização comprovadas. Na
  dúvida, o sistema pede informação ou escala.
- **Autoridade do backend.** O modelo não decide identidade, evidência, autorização nem ação. As
  regras de autorização não foram alteradas nesta versão.
- **Controle financeiro.** Teto de gasto, livro conciliado com a conta do provedor e verificação
  de reservas abertas antes de retomar uma execução.
- **Execução recuperável.** Os checkpoints permitem interromper e retomar o lote sem reprocessar
  nem reenviar pedidos concluídos.
- **Saída íntegra.** O CSV tem as seis colunas do contrato e IDs únicos. Uma execução incompleta
  gera apenas um arquivo marcado como parcial, com manifesto de contagens. Pedidos não
  processados ficam sem decisão, nunca são preenchidos.
- **Privacidade.** Base, rótulos, logs e credenciais ficam fora do repositório. Só agregados
  revisados são compartilhados.
- **Conferência independente de autorização.** Os 46 envios dos rotulados foram reconferidos
  por um roteiro separado do agente. Ele relê o cadastro de centros e solicitantes e reaplica as
  regras de folha e de área dona. Resultado: 46 de 46 permitidos, todos pela regra da área dona,
  com centro explícito na via original e protocolo e arquivo iguais ao gabarito. A conferência
  usa o centro e o remetente registrados na auditoria do agente. Ela confirma a aplicação das
  regras, mas não a extração do centro a partir do documento.

## 6. Limitações e evolução para produção

**Limitações materiais para ler os resultados:**

- **Cobertura do lote.** O lote oficial não foi processado por completo no prazo. A entrega traz
  só as decisões efetivamente produzidas. A cobertura é a indicada na seção 4, e o restante
  pode ser processado retomando o mesmo checkpoint.
- **Avaliação não cega.** Os 200 rotulados orientaram o diagnóstico. O desempenho em pedidos
  novos pode ser inferior.
- **Escopo da conferência de segurança.** A conferência independente cobre os 46 envios dos
  rotulados. No lote oficial, os envios são protegidos pelas mesmas regras automatizadas e não
  passaram por conferência independente.

**Evolução para produção:**

1. Recuperar a vazão com uma otimização da recuperação documental que reproduza exatamente a
   versão de referência, validada por comparação automática antes da liberação.
2. Reservar um conjunto rotulado não usado no desenvolvimento para medir a generalização.
3. Incorporar ao lote a conferência independente de autorizações já usada nos rotulados, como
   etapa obrigatória. Acrescentar uma checagem amostral do centro contra o documento original.
4. Monitorar, em produção, a taxa de escalonamento e de pedidos de informação, que concentram
   o custo operacional remanescente.
5. Reavaliar a investigação complementar por LLM só onde as métricas mostrarem mudança de
   decisão.
