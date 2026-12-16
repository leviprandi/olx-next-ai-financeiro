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
sem mudar nenhuma decisão. A etapa foi desligada no perfil de produção do lote. O tempo dos 200
pedidos caiu de 712 s para 438 s (−38%), sem perda de controle.

**Evolução técnica.** O acerto da ação passou de 38,5% na versão inicial integrada para 68,5%
na versão final, um ganho de 30 pontos percentuais. Em vez de ajustar o modelo, a equipe corrigiu
os dados de origem e a verificação.

**Resolução automática segura.** 46 pedidos (23%) foram resolvidos de ponta a ponta, com envio do
comprovante. Nenhum envio teve protocolo, arquivo ou autorização incorretos, e nenhum pedido que
não devia receber comprovante o recebeu. A conferência independente confirmou as 46
autorizações.

**Potencial de redução de trabalho manual.** Nesta amostra, 127 dos 200 pedidos (63,5%) não
chegaram à fila do Financeiro: 46 foram resolvidos com envio e 81 receberam um pedido de
informação dirigido ao solicitante. Os 73 restantes chegaram ao Financeiro já escalados, com a
justificativa. É um indicador de potencial, não uma medição em produção: parte dos pedidos de
informação volta com dados complementares, e o maior ganho futuro está em converter esses
casos em envios. A avaliação usa 200 pedidos rotulados que orientaram o desenvolvimento e não
mede a generalização para pedidos novos.

| Indicador da versão final | Resultado |
| --- | --- |
| Acerto da ação nos 200 rotulados | 68,5%, contra 38,5% da versão inicial integrada (+30 p.p.) |
| Envios nos 200 rotulados | 46, todos com protocolo e arquivo corretos |
| Autorizações dos envios, conferência independente | 46 de 46 permitidas; 0 negadas ou indeterminadas |
| Lote oficial entregue | 380 de 7.800 pedidos (4,87%), processados de ponta a ponta |
| Custo da avaliação dos 200 | US$ 0,0230 incrementais |
| Vazão nos 200 | 27,38 pedidos/min, 3,28 vezes a da primeira avaliação integrada |
| Testes automatizados | 793 aprovados |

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
| Falhas técnicas | 1, registrada na auditoria |
| Retenções e reservas financeiras em aberto | 0 e 0 |
| Autorizações, conferência independente | 46 permitidas pela regra da área dona; 0 negadas, indeterminadas ou não verificadas |
| Centro de custo dos envios | 46 explícitos na via original; nenhum por centro padrão do fornecedor |
| Tempo total e vazão | 438,33 s; 27,38 pedidos/min com quatro workers |
| Latência por pedido | p50 de 6,81 s; p95 de 21,02 s |
| Custo | US$ 0,0230 incrementais; US$ 0,1953 acumulados no projeto até esta avaliação |

Matriz de confusão (linhas: ação esperada pelo gabarito; colunas: ação decidida):

| Esperado \ Decidido | Enviar | Pedir informação | Escalar | Total |
| --- | ---: | ---: | ---: | ---: |
| Enviar | 46 | 22 | 32 | 100 |
| Pedir informação | 0 | 50 | 0 | 50 |
| Escalar | 0 | 9 | 41 | 50 |

A coluna de envios só tem casos em que o envio era o esperado. Nenhum pedido que deveria ser
recusado, esclarecido ou escalado recebeu comprovante. Os 54 envios esperados que não foram
feitos viraram pedido de informação ou escalonamento: o erro se concentra no lado conservador,
com custo operacional e sem risco de exposição. Todos os pedidos de informação esperados e
82% dos escalonamentos esperados foram acertados.

**Evolução.** A versão inicial integrada acertou 38,5%. A versão final chega a 68,5%, um ganho
de 30 pontos percentuais, sem nenhum envio indevido. O ganho veio da correção dos dados de
origem e da verificação, sem afrouxar o critério de envio. Os resultados de etapas
intermediárias do desenvolvimento não são apresentados como desempenho da versão final.

| Lote oficial | Resultado |
| --- | --- |
| Pedidos do lote | 7.800 |
| Predições entregues | 380 (4,87%): 101 enviar, 151 pedir informação, 128 escalar |
| Concluídos pelo fluxo completo | 375 |
| Pedidos não processados | 7.420, sem predição e sem preenchimento |
| Falhas técnicas e retenções abertas | 5 falhas técnicas; 0 retenções |

**Qualidade de engenharia.** A suíte tem 793 testes aprovados e 1 pulado, com fixtures
sintéticas, Ruff sem apontamentos, Python fixado e lockfile reprodutível. A recuperação
documental reproduz exatamente a versão de referência. Os testes cobrem o perfil de quatro
workers, a retomada sem reenvio e a exportação parcial.

**Dados heterogêneos.** A ingestão lê XML em dois layouts, TXT delimitado por `;`, por `|` e de
largura fixa, planilhas XLSX com várias abas e cabeçalhos variáveis, e pedidos em CSV, JSON do
Slack e EML. Cada campo preserva a proveniência. Defeitos ficam visíveis, em vez de serem
corrigidos por inferência.

**Custo.** A avaliação integrada dos 200 custou US$ 0,0230, cerca de US$ 0,0001 por pedido. O
custo acumulado do projeto até ela foi de US$ 0,1953, sob teto e livro financeiro conciliado.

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

- **Cobertura do lote.** O CSV entregue cobre 380 dos 7.800 pedidos oficiais (4,87%). Os
  demais podem ser processados retomando o mesmo checkpoint, com o mesmo agente.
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
