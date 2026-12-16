# Next AI — Grupo OLX | 05 — Decisões arquiteturais e estratégia de implementação

## Adendo de 16/12/2026 — Missão Evidências v1.1

A identificação contextual por evidências observáveis e a autorização
independente foram ratificadas para as três ações oficiais simuladas.
As decisões operacionais anteriores que usavam PI-04, PI-R, T1–T4,
admissões residuais, bloqueio global por órfãos e certificação universal
ficam revogadas como critérios desta missão. Fica revogada também a
triagem sem envio como entrega da missão. Os textos, commits,
contraexemplos e pareceres históricos permanecem preservados.

ETL, SQLite, proveniência e verificador determinístico continuam como
base. O backend deve executar recuperação estruturada e documental,
verificar cobertura e preservar conflitos materiais antes de autorizar
envio. A conveniência de pular inferência investigativa depende de
ambas as buscas e dos gates. O modelo investiga por ferramentas
tipadas, com projeção autorizada e minimizada. Decisão, autorização e
saída permanecem no backend. Esses itens são requisitos de execução,
sujeitos à comprovação em ensaio.

A exigência anterior de inferência local para esta etapa DEV é
substituída pontualmente pela escolha condicional do DeepSeek V4.1
Flash 1214 via OpenRouter. Fica revogada a prioridade de StepFun da
missão v1.1. DeepInfra é a primeira opção quando o endpoint cumprir
privacidade, compatibilidade, preço e tool calling. StepFun dependia dos mesmos
requisitos. Após consulta ao catálogo e à lista ZDR, a retomada fixou
deepseek/deepseek-v4.1-flash-1214 e deepinfra/fp8, com ZDR, coleta negada
e fallback desabilitado. A confirmação operacional permanece dependente
do preflight autenticado, executado pelo candidato em sua conta DEV. A exceção
DEV cobre exclusivamente fixtures sintéticas independentes. Dados
oficiais, privados, derivados ou pseudonimizados ficam fora de
qualquer acesso ou transferência da missão.

O teto de US$ 5 é compartilhado pelo preflight, ensaios, auditoria e
etapas futuras autorizadas. A janela DEV de 75 minutos teve como
primeiro registro 01h47m47 de São Paulo, com limite nominal às
03h02m47. [Plano](00_plano_execucao.md#adendo-de-16122026--missão-evidências-v11)

**Versão:** v1.2 — ratificação final, encaminhamentos do parecer independente e autorização do Pacote 0, 14/12/2026 às 16h44 (São Paulo).

**Estado:** D01–D34 ratificadas pelo candidato, com os encaminhamentos da revisão independente aceitos em 14/12/2026. Arquitetura encerrada. Pacote 0 autorizado; preparação inicial da conta DEV concluída segundo relato do candidato. Contratos, worktrees e benchmark ainda pendentes. A liberação dos Pacotes 1A/1B depende dos gates do Pacote 0; execução privada e lote dependem dos gates posteriores. Não há autorização nova para transmissão externa, commits de agentes, pushes ou publicação. Não foram produzidas medições novas nesta consolidação.

**Objetivo:** entregar um agente financeiro funcional, seguro, auditável e reproduzível, proporcional ao prazo do desafio, com possibilidade de evolução empresarial sem afirmar escalabilidade ainda não demonstrada.

## 1. Fontes, hierarquia e restrições

1. Requisitos oficiais: portal do desafio (https://public-html-3cbcc7.netlify.app/), política de atendimento, dicionário de layouts e README da base. O desafio exige um agente com IA; não exige banco vetorial, infraestrutura distribuída, interface gráfica ou envio real.
2. `03_regras_negocio.md` v1.0, com 36 decisões e REV-01–REV-07, é a referência normativa interna para comportamento, autorização, privacidade e avaliação. Este documento não a substitui. R1 e R2, aprovadas nas rodadas arquiteturais, especificam sua implementação.
3. `00_plano_execucao.md`, `01_Diagnostico_Inicial_Next_AI_OLX.md`, `02_auditoria_dados.md` (incluindo errata da leitura de centavos com sinal) e `08_registro_uso_ia.md` registram estado, evidências e histórico. Pesquisas são insumos, não autoridade normativa.
4. Pesquisas consultadas: `04_pesquisa_tecnica.md`; `02_Pesquisa_Arquitetura_Agentiva_Hibrida_Financeiro.md`; `01_Parecer_Modelos_Locais_Agente_Financeiro_2026-12-14.md`; `01_Parecer_Complementar_Inferencia_Local_Externa_Hibrida_2026-12-14.md`; `03_engenharia_dados.md`; pareceres independentes do Claude. Preservar os arquivos originais. Os pareceres não demonstram desempenho no Mac nem qualidade do agente implementado.
5. Deliberações D01–D34 e ajustes posteriores expressamente aprovados prevalecem sobre propostas arquiteturais anteriores que lhes sejam incompatíveis. Não modificar silenciosamente regras aprovadas. Detalhes rotineiros de implementação podem ser definidos pelos responsáveis dentro dos contratos e invariantes; mudanças de segurança, escopo essencial e comportamento financeiro exigem deliberação.

**Prazo:** conclusão técnica pretendida em 15/12 à noite; publicação pretendida em 16/12 às 10h; prazo oficial 16/12 às 14h; banca 17/12 às 10h, até 10 slides, 15 minutos de apresentação e 10 de perguntas (BRT). As duas primeiras datas são metas internas. Preservar tempo para processamento, validação e entrega.

## 2. Síntese arquitetural

**Arquitetura agentiva híbrida com recuperação prioritariamente determinística e motor determinístico de decisão.**

*Hybrid Agentic Architecture with Deterministic-First Retrieval and a Deterministic Decision Engine.*

A IA interpreta todas as solicitações elegíveis, podendo investigar seletivamente com ferramentas restritas. O backend estabelece identidade, recupera e verifica evidências, aplica autorização e escolhe a ação final. A ingestão dos comprovantes estruturados utiliza parsers especializados, não inferência indiscriminada. O ranking organiza hipóteses, mas não substitui condições obrigatórias de decisão. Determinismo facilita verificação, não garante verdade.

```mermaid
flowchart TD
  F[Arquivos originais privados] --> ETL[Ingestão especializada e recuperação verificável]
  ETL --> DB[(SQLite financeiro: somente leitura em atendimento)]
  R[Solicitação] --> I[Backend: identidade cadastral]
  I -->|Identidade inválida| P[Motor determinístico]
  I -->|Elegível| L[LLM: interpretação estruturada]
  L --> V[Validação semântica e estrutural]
  V --> B[Recuperação estruturada obrigatória]
  DB --> B
  B --> G{Investigar pode ajudar?}
  G -->|Não: Fast Path| E[Verificador independente]
  G -->|Sim: Investigation Path| T[Ferramentas restritas]
  T --> DB
  T --> A[Gate de autorização e minimização de contexto]
  A --> H[LLM: hipóteses investigativas]
  H -->|Dentro do orçamento| T
  H --> E
  E --> P
  P --> O[Enviar / Pedir informação / Escalar]
  O --> S[Templates e validação de saída]
  S --> X[(SQLite de execução: auditoria e checkpoints)]
  X --> CSV[CSV oficial validado]
```

O diagrama representa fluxo lógico, não execução concorrente obrigatória. Validações e consultas obrigatórias são responsabilidade do backend; resultados internos completos nunca são expostos integralmente ao LLM por padrão. Todo encerramento passa pela política. Não há envio real de comprovante.

## 3. Rodada 01 — Arquitetura, IA e autonomia

### D01 — Denominação da arquitetura (aprovada)
Adotar a denominação da seção 2. A prioridade determinística refere-se à recuperação; não dispensa interpretação inicial por IA conforme D11.

### D02 — Armazenamento e desacoplamento (aprovada)
SQLite para o case. PostgreSQL como candidato futuro se volume, concorrência, disponibilidade ou compartilhamento entre serviços justificarem. A camada de acesso a dados oferece operações de negócio tipadas sem acoplar agente e regras à implementação SQL. Não implementar dois sistemas gerenciadores de banco de dados (SGBDs) diferentes nesta entrega: utilizar somente SQLite, com duas bases fisicamente separadas (financeira e execução), conforme D13. PostgreSQL não será implementado agora; não prometer migração automática. Uma futura migração exige adaptações de consultas, tipos, índices, transações, concorrência e testes. SQLite suporta múltiplos leitores; sua escrita concorrente é limitada, não se presume corrupção por múltiplas sessões.

### D03 — Evolução e escalabilidade (aprovada)
Priorizar entrega funcional, segura e de qualidade. Medir desempenho para o volume do case. Escalabilidade empresarial é hipótese a validar posteriormente, conforme requisitos da OLX, sem presumir infraestrutura disponível. Não introduzir microserviços, filas distribuídas, GPU dedicada, Kubernetes ou alta disponibilidade antecipadamente.

### D04 — Autonomia agentiva delimitada (aprovada)
Agente único, com interpretação estruturada e investigação seletiva: formula hipóteses e escolhe operações de catálogo fechado. Não adotar autonomia irrestrita ou multiagentes. Caminho rápido e investigativo compartilham verificador e política.

### D05 — Autoridade exclusivamente determinística (aprovada)
Backend controla identidade, consultas, suficiência, cobertura, autorização, conflitos, seleção de via, decisão, geração e validação da saída. LLM não concede acesso, altera regras, inventa evidências ou confirma pagamento por julgamento isolado. Sem SQL livre, shell, acesso arbitrário a arquivos, internet, alteração de dados ou envio real pelo agente.

### D06 — Ferramentas restritas (aprovada)
Catálogo inicial: `resolver_fornecedor`, `buscar_pagamentos`, `consultar_ocorrencias`, `consultar_lacunas`. Operações somente leitura, argumentos tipados, escopo validado, resultados autorizados e minimizados. Ver D31.

### D07 — Roteamento objetivo (aprovada com adendo)
Backend aciona investigação adicional apenas diante de incerteza resolvível por novas evidências, por exemplo, divergência interpretativa ou múltiplas hipóteses distinguíveis. Fast Path pode resultar nas três ações: enviar, pedir informação ou escalar. Identidade inválida, negativa comprovada ou informação ausente sem investigação útil não justificam chamadas adicionais. No Pacote 0, definir motivos investigáveis fechados, sustentados por evidência, com operação permitida potencialmente útil e orçamento disponível; não investigar quando decisão já fundamentada ou quando não houver evidência acessível capaz de alterar a conclusão. O verificador e o roteador são determinísticos; o LLM pode sugerir hipóteses, não acionar investigação por confiança declarada. Não confundir negação com autorização indeterminada; observar AUT-05 e OPR-02. Confiança autorrelatada do modelo não é gate.

### D08 — Prioridades de implementação (aprovada com ressalva do candidato)
Ingestão, recuperação determinística, interpretação por LLM, investigação agentiva delimitada, roteamento, decisão, segurança, auditoria e testes críticos são essenciais. Ordem de construção representa dependências, não importância relativa. Simplificar a investigação para preservar viabilidade, sem removê-la silenciosamente. Entregar somente um interpretador de IA não equivale à arquitetura aprovada: eventual contingência deve ser explicitamente deliberada e registrada como limitação. Comparação ampliada e otimizações avançadas são condicionais.

### D09 — Inferência agnóstica de provedor (aprovada com ressalva)
Interface comum de inferência, inicialmente um modelo residente. Inferência local é candidata em produção se infraestrutura, qualidade e desempenho permitirem; externa depende de autorização e governança; híbrida somente se ganho demonstrado. Ollama é o runtime local inicial. llama.cpp é contingência, oferece controle granular, mas demanda gerenciamento mais manual e maior manutenção esperada; adotar somente por limitação concreta. Nenhuma transmissão de dados reais do case a provedores externos está autorizada. Não implementar adaptadores externos ou múltiplos runtimes antecipadamente.

### D10 — Seleção experimental (aprovada)
Priorizar Maritaca S5 Nano Q4_K_M e Qwen3.5-9B Q4_K_M; Qwen3.5-4B Q4_K_M como contingência. S5 BR-SP e GPT-6 Luna são candidatos externos condicionais, não selecionados nem autorizados. Não presumir disponibilidade, compatibilidade, qualidade, custo final ou velocidade; verificar ambiente e medir. Modelos de programação da D32 são distintos do LLM de atendimento. Não usar assinaturas pessoais como API improvisada nem contornar cotas.

### D11 — Interpretação inicial universal nas solicitações elegíveis (aprovada com alteração)
Adotar alternativa A: LLM interpreta todos os pedidos elegíveis inicialmente. A alternativa C (dispensar LLM com roteador semântico) fica para investigação futura, pelo risco de perder nuances e pelo esforço de validação. Identidade comprovadamente inválida pode encerrar cedo sem inferência. Fast Path dispensa apenas chamadas investigativas adicionais; não é um caminho exclusivamente de envio. Validar interpretação antes de recuperar dados, incluindo evidência literal e conflitos; regras determinísticas também podem errar. Não mudar a estratégia por desempenho sem deliberação.

## 4. Rodada 02 — Engenharia de dados e recuperação

### D12 — Stack de dados (aprovada com ajustes)
Python 3.14 convencional, versão de manutenção fixada após checagem de compatibilidade; eventual downgrade apenas com justificativa discutida. lxml, openpyxl, bibliotecas padrão (`csv`, `codecs`, `json`, `email`, `decimal`, `hashlib`, `pathlib`, `re`, `unicodedata`, `datetime`, `zoneinfo`), Pydantic, SQLite e RapidFuzz. `defusedxml` nos caminhos compatíveis, especialmente proteção do XLSX. `charset-normalizer` somente se houver dificuldades de codificação não resolvidas. Pandas auxiliar na análise/avaliação, não núcleo de ingestão. Sem ORM inicialmente. Interpretar moeda com Decimal e armazenar centavos como INTEGER; preservar valor original, sinal, precisão e identificadores textuais. Não arredondar silenciosamente, nem converter deliberadamente para float. Células Excel numéricas exigem validação de precisão e inspeção da representação XML se necessário.

### D13 — Medalhão conceitual e separação física (aprovada com ajuste)
Bronze: arquivos originais, inventário e hashes. Silver: ocorrências físicas, campos originais e normalizados, qualidade, proveniência, recuperação, defeitos e conflitos. Gold: pagamentos lógicos e cadastros operacionais; não elimina acesso à quarentena. Sem data lake. Um único SGBD (SQLite), com dois arquivos de banco fisicamente separados, conforme D02: financeiro e execução (nomes ilustrativos `financeiro.db`, `execucao.db`). Apenas ingestão constrói/reconstrói a base financeira; atendimento usa snapshot estável em `mode=ro`, com permissões e verificações de integridade. Banco de execução guarda solicitações, decisões, eventos, cobertura, checkpoints e métricas sob escrita controlada. Separação física não basta como barreira de segurança. Esquema físico flexível, preservando invariantes e referências. Não criar subsistema documental desnecessário: ocorrências apontam para os arquivos originais de comprovantes.

### D14 — Parsers especializados e recuperação verificável (aprovada com ajuste)
Adaptadores por layout: XML v1/v2 (podem coexistir no arquivo), TXT `;`, `|` e largura fixa de 103 caracteres, Excel com detecção de cabeçalhos/aliases e abas; CSV, JSON Slack e EML para pedidos; cadastros conforme fontes. Três níveis: (1) parsing estrito, (2) recuperação verificável de fragmentos originais completos ou correções inequívocas, com validação independente, (3) quarentena. `recover=True` é diagnóstico/localização de evidência, não certificação: confrontar fragmentos e limites com origem, considerando codificação, comentários, CDATA e contexto; não inventar campos. TXT deslocado só recuperar com regra comprovada, não por tentativa até tipos aceitarem. Codificação declarada/conhecida, decodificação estrita, heurística apenas se necessária. Não ignorar bytes/linhas. Excel: conferir dimensões, não executar fórmulas, distinguir cache e valor verificado. Registrar partes não segmentadas e defeitos sem perder cobertura. Proteger XML contra entidades, DTD, rede e expansão; XLSX contra ZIP excessivo, caminhos inseguros, links externos e conteúdo ativo. Não usar regex genérica como parser XML.

**Evidências que motivam a decisão:** auditoria exploratória de 175 arquivos financeiros e 150.025 registros candidatos; 10 XML estritamente rejeitados, 4.997/5.000 blocos explorados nesses arquivos, 4.847 protocolos exclusivos, 241 linhas TXT fora do layout. Esses números não são métricas do ETL definitivo nem certificam recuperação.

### D15 — Qualidade por campo e quarentena (aprovada; R1 incorporada)
Distinguir `PRESENT` validado, `ORIGINAL_ABSENT`, `ORIGINAL_EMPTY`, `INVALID`, `PARSE_FAILED`, `UNKNOWN_TRUNCATED`; registrar recuperação/derivação e conflitos separadamente. Qualidade depende da finalidade, não descartar registro inteiro por defeito irrelevante. Quarentena pesquisável: atributos confiáveis compatíveis, incompatíveis comprovados ou desconhecidos; desconhecido não equivale a incompatível. Avaliar escopo de defeitos inclusive trechos não segmentados, sem bloquear pedidos comprovadamente não relacionados. Lacuna relevante não pode produzir falsa unicidade.

**R1 / AUT-02 e QDD-02:** fallback ao centro padrão exige evidência específica de ausência/vazio original em registro íntegro ou fragmento recuperado individualmente validado, fornecedor identificado e centro padrão verificável, sem conflito impeditivo. Falha de leitura, truncamento indeterminado ou centro explícito inválido não autorizam fallback automático. Outras ocorrências confiáveis do mesmo protocolo podem ser investigadas sem ocultar conflitos. Incluir testes de ausência legítima, recuperada comprovada, falha de extração e valor inválido.

### D16 — Identidades, duplicidades e vias (aprovada)
Pagamento lógico agrupado pelo protocolo normalizado e verificável; ocorrência física identificada por arquivo, posição e via. Preservar duplicidades legítimas, nunca fundir protocolos distintos por fornecedor/data/valor, nem inventar protocolo ausente. Conflitos materiais não resolvidos impedem envio. Preferir segunda via válida; mesma via: confiabilidade, completude, evidência de emissão e desempate estável documentado entre equivalentes. Sem preferência automática de formato ou fallback para primeira via para contornar defeito crítico. Preservar QDD-04–06. Regressão obrigatória: `-640.10` e `-000000064010` no layout fixo representam -64010 centavos; errata anterior não garante ausência de outros conflitos.

### D17 — Resolução de entidades (aprovada)
Solicitante: correspondência por metadados confiáveis e cadastro (e-mail CSV, Slack ID, From EML), não fuzzy. CNPJ fictício não deve ser rejeitado pelos dígitos verificadores reais. Fornecedor: identificador exato, normalização, aliases verificados, RapidFuzz para gerar hipóteses; colisões preservadas. Centro de custo: representação inequívoca e cadastro. Comparar nomes distintos inicialmente; Levenshtein, Damerau-Levenshtein, token sort são alternativas experimentais, não exigir todas. Calibrar no desenvolvimento e sintéticos, sem limiar universal de 85/90/95%, sem converter similaridade em probabilidade. FTS5, Splink e embeddings condicionais a lacuna demonstrada.

### D18 — Recuperação progressiva e registro de cobertura (aprovada com ajuste)
Após interpretação validada: consultas estruturadas objetivas (protocolo, fornecedor, datas, valores), resolução aproximada quando necessária, investigação agentiva se houver hipótese útil. Não parar no primeiro resultado, nem usar top-K como conjunto completo. O backend determina consultas obrigatórias por indícios e avalia concorrentes e defeitos relevantes sem filtrar por acesso de modo a criar falsa unicidade. Preservar evidências explícitas/aproximadas/inferidas/ausentes; referência temporal original e `America/Sao_Paulo` (semana anterior seg–dom, mês como intervalo, ano contextual). Aproximação expressa: hipótese experimental da meia unidade da última precisão (15,4 mil ± R$50); não ampliar valores exatos por ausência de match. Não impor combinação universal de campos. Busca conclusiva é distinta de busca incompleta.

**Registro de cobertura (simples, backend):** pedido, consulta e versão, obrigatoriedade, parâmetros, estado (executada/falhou/pendente/não aplicável), razão da não aplicabilidade, quantidade de candidatos, referências, defeitos/limitações, snapshot e duração. Verificador avalia execução das consultas, cobertura dos dados e aderência semântica ao pedido; registro não prova sozinho completude ou correção. Detalhes ficam na auditoria restrita. Se houver saída antecipada legítima, registrar razão e não aplicabilidade conforme política.

### D19 — Engenharia e reprodutibilidade (aprovada)
uv, `pyproject.toml`, `uv.lock`, `.python-version`; Ruff para lint e formatação; pytest para testes; Hypothesis dirigido a propriedades críticas se o prazo permitir (D20). `logging` para observabilidade, registros SQLite estruturados para auditoria; não logar conteúdo privado indiscriminadamente. `pathlib` e `re` para arquivos/padrões, `unicodedata` para chaves auxiliares com original preservado, `datetime`/`zoneinfo` e `tzdata` se necessário. Índices SQL proporcionais a consultas (protocolo, fornecedores, data/valor e ocorrências), validar com EXPLAIN QUERY PLAN. Chaves estrangeiras habilitadas por conexão, PK/FK/UNIQUE/CHECK/NOT NULL e STRICT quando aplicáveis; permitir representar dados defeituosos na Silver. Idempotência: IDs estáveis, origem e hashes, sem duplicar reexecuções nem perder ocorrências genuínas. Versionar Git (apenas conteúdo permitido), hashes e metadados: código/estado, base e parsers, esquema, regras, modelo/digest/quantização/runtime, prompts, configuração, execução e resultados. Não misturar configurações incompatíveis. Sem DVC/MLflow ou observabilidade distribuída.

### D20 — Controle de escopo (aprovada)
P0 essencial: stack de entrega, ingestão, interpretação inicial por IA, investigação delimitada, recuperação, política, segurança, testes críticos, avaliação, processamento de 8.000 e exportação de 7.800, oito entregáveis. P1 igualmente obrigatório, porém enxuto: idempotência, quarentena, proveniência, cobertura, versionamento, logging/auditoria, benchmark reduzido e checkpoints. P2 condicional: Hypothesis adicional, baseline AVL-04, otimização de concorrência/cache, alternativas de runtime/modelo e recuperação. Se desempenho insuficiente ameaçar prazo, otimização necessária deixa de ser opcional. P3 futuro: PostgreSQL, roteamento adaptativo da interpretação inicial, inferência empresarial/híbrida, infraestrutura de filas/workers, OpenTelemetry, CI/CD, autenticação corporativa, segredos, versionamento avançado e testes em escala. Adotar melhoria não obrigatória somente com necessidade/benefício e sem comprometer entrega. Simplificar mecanismo não é retirar controle obrigatório.

## 5. Rodada 03 — Segurança, execução e avaliação

### D21 — Fronteiras de confiança (aprovada com ajuste)
LLM e conteúdo de arquivos/pedidos não são autoridades. Backend valida schemas e argumentos, controla identidade, catálogo, limites, acesso a arquivos e dados; consultas parametrizadas; base financeira somente leitura; isolamento de rede do runtime de atendimento (loopback/local, sem cloud), sem ferramentas de shell, SQL livre ou internet. Tratar prompt injection direta/indireta como ameaça; instruções não substituem controles. **Gate 1:** verificar autorização antes de disponibilizar dados financeiros recuperados ao LLM, inclusive local; negar exposição se indeterminada; minimizar resultados. Backend mantém conjunto interno completo para AUT-05, sem expor dados protegidos nem sinais que revelem indevidamente sua existência ao solicitante. Pode informar ao LLM estado genérico inconclusivo. **Gate 2:** verificar cumulativamente OPR-03 e privacidade antes da ação/saída. Proteger logs, CSV, caminhos e parsers. Separar ambientes dos agentes de programação conforme D32.

### D22 — Limites configuráveis (aprovada)
Valores iniciais: 1 interpretação inicial + até 1 correção; até 4 turnos adicionais e 4 tentativas de ferramentas investigativas, 1 ferramenta por turno, parar após 2 turnos consecutivos sem progresso; até 20 resumos autorizados por retorno; concorrência inicial 1; sem histórico entre pedidos. Tentativas inválidas/rejeitadas/repetidas consomem orçamento. Consultas obrigatórias do backend não limitadas pelo orçamento investigativo. Conjunto completo mantido internamente. Timeout/contexto ajustados por benchmark. Configuração centralizada e validada, registrada na execução, nunca alterada pelo LLM ou usada para desligar controles críticos. Encerrar quando evidência suficiente, ausência de progresso útil ou limite; decisão segue OPR-02.

### D23 — Decisão e fail-closed (aprovada)
Módulo Python independente, estados explícitos, funções testáveis. Aplicar precedência OPR-02: identidade inválida/conflitante ou negativa comprovada para pagamento solicitado; conjunto plausível delimitado e integralmente proibido -> escalar. Permissões mistas não eliminam ambiguidade. Esclarecimento útil e seguro -> pedir informação; ausência conclusiva ou impedimento interno insolúvel pelo solicitante -> escalar. Enviar exclusivamente com OPR-03 cumulativa. JSON inválido, erro de consulta, autorização indeterminada e conflito relevante não constituem autorização. Timeout não determina ação automaticamente: aplicar política às evidências disponíveis. Usar códigos OPR-05 e justificativa mínima. Falha sistêmica deve ser registrada, tratada e não mascarada.

### D24 — Privacidade, templates e R2 (aprovada)
Separar mensagem ao solicitante, artefato oficial de avaliação e auditoria privada. Rascunhos determinísticos, PT-BR cordial até 5 linhas: envio cita fornecedor/data/valor autorizados; pergunta especifica informação faltante sem revelar existência/multiplicidade de pagamentos protegidos; escalonamento informa retorno do Financeiro. Omitir conta, agência, barras, autenticação bancária e nomes de solicitantes; não enviar comprovante real.

**R2 / PRI-04:** em escala por autorização indeterminada ou qualidade insuficiente com pagamento inequivocamente identificado, preencher protocolo verificável no artefato de avaliação e arquivo somente se origem determinada, respeitando exceções de privacidade. Sem identificação confiável, ambos vazios. Não confundir artefato com rascunho. Para outras ações, aplicar PRI-04: envio protocolo/arquivo da via; escala por negativa ou conflito com identidade demonstrada, protocolo e arquivo se determinado; pedido de informação com conjunto confiavelmente delimitado lista protocolos verificáveis em ordem crescente separados por ` | `, até 6, seguido de ` | ...` somente quando >6 demonstrados, arquivo vazio; sem conjunto delimitado, ambos vazios. Não fabricar referências. Justificativa mínima, sem dados protegidos adicionais. Validar CSV contra injeção de fórmulas e contrato oficial; não alterar campos obrigatórios arbitrariamente para sanitizar.

### D25 — Lote, retomada e contingência (aprovada com ajuste)
Fila/estado persistente simples em SQLite (pendente, processando, concluído, falha). Persistência transacional por pedido, recuperação de interrompidos, sem duplicar conclusões. Fixar snapshot, modelo, prompts, regras e configuração; alteração relevante exige reprocessamento controlado e documentação. Processar 8.000; separar 200 rotulados e 7.800 oficiais. Não deixar linhas faltantes; tratar falhas com política segura e rastreável, sem ocultar incidência.

**Risco imediato:** 8h com 20% de margem para 8.000 pedidos implica 2,88 s efetivos por pedido (~20,83 pedidos/min), cenário de planejamento, não medição. Benchmark antecipado no Pacote 0/início do Pacote 1. Medir qualidade e throughput fim a fim; se insuficiente, reduzir tokens/contexto sem perder evidência, limitar thinking, testar concorrência segura, avaliar Qwen 4B, runtime alternativo se gargalo demonstrado. API externa somente após autorização específica e análise de privacidade/custo; não transmitir dados do case automaticamente. Se nenhum candidato satisfizer qualidade/prazo, escalar ao candidato decisão de contingência; não remover IA/investigação, enfraquecer segurança nem alterar D11 silenciosamente. Reservar janela para lote e revisão.

### D26 — Avaliação e benchmark reduzido (aprovada com ajuste)
Congelar divisão agrupada dos 200 rotulados antes de ajuste, aproximadamente 120 desenvolvimento/80 reserva interna, ajustar proporção para classes/casos correlatos. Todos os rótulos já examinados: reserva não é cega. Benchmark: 30 sintéticos de triagem para S5 Nano e Qwen 9B; pequena amostra representativa local da partição de desenvolvimento (20 como referência ajustável), somente no ambiente privado; 60 sintéticos reservados para confirmação do candidato selecionado. Separar exemplos de ajuste. Medir qualidade semântica, schema, ferramentas, latência, throughput e falhas; escolher modelo que satisfaça qualidade e prazo. Sem comparação extensa. Não usar 7.800 sem rótulos para calibrar ou rotular informalmente; verificar estrutura, distribuição, falhas e tempo, sem alegar acurácia.

Métricas AVL-02/05: matriz de confusão, acurácia e precisão/recall por ação, protocolo e arquivo corretos nos envios, envios incorretos/não autorizados, automação segura com denominadores, taxa de investigação, intervenções, tempo ETL/lote, throughput, custo/desembolso efetivo e custo por pedido, tokens quando aplicável; p50/p95 e memória se viável. Avaliação sintética separada. Não impor meta arbitrária de acurácia. Baseline sem IA condicionado ao prazo (AVL-04); sem comparação, não alegar ganho incremental medido. Valor empresarial: volume × tempo manual × fração de automação segura; descontar trabalho residual/custos e explicitar hipóteses de produção, sem confundir capacidade liberada com redução de despesas.

### D27 — Testes críticos e gates (aprovada; bateria congelada)
pytest prioritário: identidade desconhecida/conflitante/forjada; centro de outra área, folha/Finanças, autorização indeterminada; permissões mistas e conjunto delimitado todo negado; recuperação XML/TXT/XLSX; quarentena e falsa unicidade; fallback R1; duplicidades e vias/conflito; centavos com sinal, exatos/aproximados; datas relativas/ano ausente; prompt injection, argumentos/chamadas proibidas; vazamentos, referências e CSV injection; idempotência, interrupção/retomada/exportação; cobertura obrigatória omitida/incompleta. Testar também isolamento e imutabilidade da base financeira, já exigidos pelas decisões de segurança. Não ampliar indiscriminadamente; acrescentar regressão necessária para defeito ou requisito. Hypothesis se tempo permitir. Gates: G1 dados contabilizados e fontes preservadas; G2 zero violações observadas nos testes críticos e nenhuma falha crítica conhecida sem tratamento (não garante risco zero); G3 IA e investigação reais fim a fim, sem escalonamento indiscriminado; G4 avaliação real com limites; G5 7.800 IDs corretos e únicos, contrato validado; G6 reprodução desde zero; G7 oito itens e revisão de privacidade. Sem números inventados.

### D28 — Publicação e revisão independente (aprovada)
Repositório público contém somente código, documentação revisada, testes/fixtures sintéticos, métricas agregadas e artefatos obrigatórios permitidos. Não incluir base, bancos privados, logs, dados pessoais, credenciais, caches, pesos ou histórico contendo material proibido. `.gitignore` é defesa complementar, não isolamento. Verificar árvore, index, histórico/referências relevantes antes de publicação; se houver contaminação, interromper e tratar com autorização, não simplesmente apagar da árvore. Claude Chat: uma revisão independente arquitetural crítica (D34). Codex: auditoria técnica final. Publicar e enviar link somente com autorização do candidato; commits e pushes também requerem autorização conforme plano vigente.

## 6. Rodada 04 — Contratos e implementação

### D29 — Monólito modular (aprovada)
Estrutura lógica candidata, adaptável sem mudança das responsabilidades:

```text
repositorio-de-codigo/            # Somente conteúdo autorizado para agentes
  input/                         # Instruções de entrada, sem dados originais
  src/olx_finance/
    contracts/                  # Interfaces essenciais compartilhadas
    ingestion/                  # Parsers, normalização, recuperação
    storage/                    # SQLite e acesso a dados
    retrieval/                  # Busca, entidades e cobertura
    agent/                      # LLM, ferramentas, investigação
    policy/                     # Autorização e decisão
    output/                     # Templates e exportação
    execution/                  # Lote e checkpoints
    config.py
    cli.py
  tests/{unit,integration,fixtures}/  # Fixtures sintéticas
  evaluation/
  results/                       # Apenas resultados revisados/autorizados
  docs/                          # Documentação autorizada
  pyproject.toml
  uv.lock
  .python-version
  .gitignore
  AGENTS.md
  CLAUDE.md                      # Referência às instruções compartilhadas
  README.md

ambiente-privado-fora-do-acesso-dos-agentes/
  Data/                          # Originais, ZIP e cadastros preservados
  runtime/                       # Bases, logs, checkpoints, predições provisórias
  docs-privados/                 # Inventários/evidências individuais, se aplicável
```

A estrutura anterior que mostrava Data/ e runtime/ dentro do projeto não deve ser interpretada como permissão de acesso pelos agentes de programação. Localização física definida pelo candidato na D32, preservando originais e histórico; caminhos privados fornecidos apenas na execução controlada. Documentar configuração de caminhos de entrada/saída sem incluir dados. AGENTS.md é instrução comum; CLAUDE.md referencia sem duplicar regras divergentes.

### D30 — Contratos mínimos (aprovada com ajuste)
Congelar apenas interfaces essenciais para integração; não congelar organização interna, número de arquivos/tabelas ou detalhes sem necessidade. Pydantic para contratos de fronteira; podem agrupar tipos relacionados. Campos abaixo são responsabilidades conceituais a concretizar pelo editor dos contratos, não schemas finais impostos por esta consolidação:

| Fronteira | Tipos conceituais | Invariantes |
|---|---|---|
| Entrada/identidade | Request, RequesterContext | ID, canal, metadados confiáveis, referência temporal; identidade e permissões só backend |
| LLM -> backend | InterpretedRequest | Intenção, menções literais, evidências, precisão, negações/correções, ambiguidades, ausências; sem autoridade financeira |
| Dados -> recuperação | PaymentOccurrence, PaymentCandidate, DataIssue | Origem, protocolo, via, qualidade, conflitos e candidatos; dinheiro exato |
| Recuperação -> verificador | RetrievalResult, CoverageRecord | Conjunto completo interno, consultas obrigatórias, limitações e versão da base |
| Verificador -> roteador/política | IdentificationResult | Estado IDP-06, conjunto e delimitação comprovada, via/origem selecionada se determinada, centro efetivo e proveniência, lacunas/conflitos, motivos investigáveis fechados |
| Política/saída | AuthorizationResult, DecisionResult, PredictionRow | Permitida/negada/indeterminada, ação, motivo, referências permitidas; nenhuma saída sem validação |

**Responsabilidades ratificadas após parecer:** Codex fornece fatos financeiros, estados de qualidade, ocorrências, candidatos e cobertura; Claude Code implementa o verificador determinístico, estado IDP-06, determinação do centro efetivo (R1), seleção da via (QDD-05), roteamento e autorização/decisão. Codex define o contrato mínimo `IdentificationResult` e interfaces no Pacote 0; Claude Code não duplica recuperação nem modifica unilateralmente contratos. A camada de dados não depende do agente; a política não depende da implementação do modelo ou SQL. Usar mocks sintéticos para integração inicial. Tipos internos permanecem livres. Mudanças de contrato necessárias são coordenadas pelo Codex e comunicadas ao outro editor, sem alterar unilateralmente invariantes aprovados.

**CSV oficial UTF-8:** `Id_pedido,acao,Protocolo,Arquivo,Justificativa,resposta_rascunho`. Enum `enviar`, `pedir_informacao`, `escalar`. Aplicar PRI-03–05 e R2; 7.800 IDs do complemento dos 200, exatamente uma vez.

### D31 — Ferramentas e resultados segregados (aprovada)

| Ferramenta | Entrada | Resultado interno |
|---|---|---|
| resolver_fornecedor | Menção ou identificador sustentado | Hipóteses e evidências cadastrais |
| buscar_pagamentos | Indícios estruturados válidos | Conjunto de candidatos e evidências |
| consultar_ocorrencias | Referência válida de candidato | Vias, origens, qualidade, conflitos |
| consultar_lacunas | Hipótese de busca delimitada | Defeitos/limitações relevantes |

Backend injeta contexto de identidade e escopo, valida parâmetros, executa consulta somente leitura, registra cobertura e separa retorno interno completo da visão do LLM autorizada/minimizada/limitada. LLM não escolhe identidade, política, permissões, versão da base ou orçamento, não certifica cobertura. Consultas obrigatórias independem das escolhidas pelo agente. Retorno não contém dados bancários ou detalhes não autorizados.

### D32 — Engenharia paralela, privacidade e integração (aprovada com ajustes)

| Responsável | Escopo |
|---|---|
| Codex — GPT-6.2 Sol Medium (preferência aprovada pelo candidato) | Pacote 0: contratos essenciais, ambiente e configuração compartilhada; ingestão, armazenamento, recuperação, matching, cobertura, testes de dados; integração final, dependências, configurações, CLI e testes integrados; auditoria técnica final |
| Claude Code Desktop Local — Claude Sonnet 5.5 Medium (preferência aprovada pelo candidato) | Adaptador de inferência, interpretação, ferramentas e investigação, política, output, execução/checkpoints e testes próprios; usar mocks dos contratos enquanto dados são implementados |
| ChatGPT | Coordenação, arquitetura, revisão crítica e mentoria |
| Claude Chat | Parecer independente arquitetural limitado a problemas críticos |
| Candidato | Aprovações, execução/autorização privada, autorização de commits/publicação e envio |

Usar raciocínio superior somente quando necessário para defeito complexo, auditoria crítica ou impedimento. Os nomes/níveis são escolhas do candidato para ferramentas de programação; disponibilidade efetiva não verificada. Não são modelos de atendimento. Cada agente edita somente seu escopo; Codex é editor único dos contratos e arquivos compartilhados durante preparação/integração. Testes separados por responsabilidade, integração pelo Codex.

**Git Worktrees:** o candidato relata Git inicializado com commit vazio; verificar apenas o estado e a referência segura, sem repetir preparação já concluída. Após autorização de versionamento, criar worktrees em diretórios distintos e branches de trabalho independentes, a partir de referência comum segura. Codex integra alterações em sequência, resolve conflitos e executa testes integrados; Claude Code não altera worktree do Codex nem arquivos compartilhados unilateralmente. Não usar pushes, commits ou publicação sem autorização vigente; obter autorização única e delimitada para commits locais necessários aos pacotes, evitando microaprovações, sem estendê-la a pushes. Não presumir Git funcional: auditoria anterior relatou falha das Command Line Tools; checar antes de depender de worktrees.

**Isolamento de dados — mecanismo adotado e preparação inicial aceita:** conta macOS `devprojeto`, sem privilégios administrativos, com OneDrive desativado. O candidato informa que sua pasta pessoal possui permissões 700 e que tentativa de leitura da pasta Data original a partir da conta DEV retornou `Permission denied`. Diretório DEV: `/Users/devprojeto/Projetos/OLX_Case_NextIA_Financeiro`, exclusivamente código, documentação autorizada e fixtures sintéticas. Os dados originais e artefatos financeiros ficam na conta pessoal, fora dos ambientes acessíveis aos agentes. Segundo o candidato, Acesso Total ao Disco e Acessibilidade dos agentes estão desativados; acesso ao Codex Computer Use foi negado. Codex iniciado em sessão com `default_permissions=":workspace"`, sem alteração das configurações anteriores; Claude Code operacional. Ambos criaram, verificaram e removeram um arquivo vazio no diretório autorizado sem prompts adicionais. Git inicializado com commit vazio pelo candidato; worktrees ainda não criadas. Não foi empregado o kit de automação do Assistente IA nem alterada sua configuração.

**Natureza da evidência:** verificações relatadas pelo candidato, aceitas para iniciar engenharia sintética, não auditoria completa nem comprovação independente pelo ChatGPT. Não instalar mecanismos adicionais de isolamento, não reconfigurar a conta ou repetir testes já relatados sem indício concreto de falha. No Pacote 0, verificar somente precondições diretamente necessárias às novas operações: diretório/conta corretos, escopo do repositório, histórico e ausência de arquivos/links privados antes de criar worktrees. Se surgir evidência de falha de isolamento, interromper a operação afetada. Worktrees e `.gitignore` não constituem barreiras de leitura. Não alterar permissões da pasta pessoal, usar sudo, criar links para dados privados ou solicitar privilégios adicionais.

**Execução privada:** candidato executa código revisado na conta pessoal, com inferência comprovadamente local, sem disponibilizar a base ao Codex ou Claude Code. Comandos de CLI e relatórios minimizados preparados na DEV e executados privadamente: contagens por categoria, tipos de falhas sem conteúdo de registros, métricas agregadas, tempos e diagnósticos sem caminhos/valores protegidos; não copiar stack traces brutos, prompts reais, bancos ou registros. Catálogo de fixtures criado a partir das descrições autorizadas de layouts/defeitos, sem reproduzir registros. Manter separação física, sem sincronização externa dos dados. Acesso local histórico do Codex durante a auditoria deve ser registrado; não é possível concluir a partir dele quais conteúdos foram enviados ao serviço de inferência de programação. Não presumir ausência nem ocorrência de exposição específica. Nenhuma nova transmissão externa de dados reais está autorizada.

### D33 — Grandes pacotes e caminho crítico (aprovada)

| Pacote | Responsabilidade e gate |
|---|---|
| 0 — Preparação (autorizado em 14/12 às 16h44) | Reaproveitar conta DEV já preparada; verificar precondições Git/escopo; preparar ambiente Python/uv/Ruff; contratos mínimos incluindo IdentificationResult e fixtures sintéticas; congelar split no ambiente privado; iniciar benchmark imediatamente. Codex cuida dos compartilhados. Liberar worktrees somente após contratos e segurança; respeitar autorização de commits locais. |
| 1A — Dados | Codex: parsers, qualidade, recuperação, SQLite, matching, cobertura e testes. |
| 1B — Agente | Claude Code: inferência, agente, política, output, execução e testes com mocks. 1A e 1B paralelos, sem concorrência de edição. |
| 2 — Integração | Codex: integrar branches, dependências, config e CLI; testar fim a fim, segurança e desempenho. Avaliação de desenvolvimento e reserva local separada. Corrigir defeitos críticos; não calibrar no lote oficial. |
| 3 — Congelamento/lote | Fixar configuração, base, versão e regras, processar 8.000 com checkpoints; validar 7.800 linhas do CSV. Reprocessar controladamente se mudança necessária. |
| 4 — Entrega | Auditoria final, relatório de qualidade/avaliação/custos, README, registro de IA e apresentação; revisão de privacidade e autorização explícita de publicação. |

Benchmark imediato assim que contrato de interpretação e fixtures existirem, sem esperar integração completa. Execução privada com participação do candidato; não delegar leitura da base aos agentes externos. Poucas intervenções manuais, grandes pacotes com gates e autonomia em decisões rotineiras; solicitar decisão humana apenas para bloqueios, alterações de arquitetura/regra, contingência material, autorização de dados/versionamento/publicação. Documentar incrementalmente durante todos os pacotes. Reservar janela do lote pelo throughput medido, sem prometer horários não comprovados. Não ampliar escopo.

### D34 — Consolidação e revisão (aprovada com ajustes)
Este documento consolida D01–D34, preservando `03_regras_negocio.md` v1.0, com especificações R1/R2. Atualizar `00_plano_execucao.md` e `08_registro_uso_ia.md` na próxima janela autorizada, registrar as três pesquisas, parecer complementar, revisão independente e aceites. `06_experimentos.md` registra testes/modelos/versões/medições; `07_avaliacao_resultados.md` qualidade, resultados e limites; README reprodução/escopo. Documentos e entregáveis atualizados durante implementação, não apenas ao final. Revisão única pelo Claude Chat exclusivamente para violações das regras, contradições críticas, riscos de segurança, lacunas contratuais impeditivas ou bloqueios reais. Sem pesquisa nova, reabertura de decisões por preferência tecnológica ou otimização cosmética. Parecer não equivale a aprovação automática. Revisão independente concluída: aprovado com ressalvas não impeditivas. O candidato ratificou os encaminhamentos A–D e observações complementares em 14/12/2026 e autorizou o Pacote 0. Não realizar outra pesquisa, revisão arquitetural ou rodada de deliberação; resolver questões concretas durante engenharia, respeitando gates. Publicação permanece gate separado. Nenhuma ação na máquina do candidato foi realizada pelo ChatGPT nesta consolidação.


## 7. Encaminhamentos ratificados do parecer independente final

- **A — Pacote 0, gate para 1A/1B:** definir IdentificationResult, interface do verificador, estados IDP-06, motivo investigável objetivo e responsabilidades conforme D30/D32. Testes sintéticos mínimos de contrato e mocks compatíveis, sem congelar detalhes internos.
- **B — Pacote 1A, antes da avaliação integrada:** avaliar falsa ambiguidade na partição de desenvolvimento já congelada, sem ajustar com os 7.800 ou a reserva. Defeito comprovadamente incompatível não bloqueia; atributo desconhecido não é incompatível; usar escopo demonstrável e evidências compatíveis. Fragmento sem escopo determinável registra limitação de cobertura, sem certificar ausência/unicidade indevidamente. Registro sem protocolo coincidente não é automaticamente fundido nem assumido outra transação. Não usar ausência de indício literal em trecho corrompido como prova suficiente de irrelevância. Quantificar impacto e documentar tratamento; preservar IDP/QDD/OPR e não reduzir segurança para melhorar métrica.
- **C — preparação inicial aceita:** conta devprojeto conforme D32. No Pacote 0 preparar CLI e diagnósticos minimizados, catálogo de defeitos sintéticos e instruções de execução privada; não construir isolamento adicional sem falha concreta. Não reabrir a decisão de isolamento.
- **D — benchmark imediato:** medir interpretação com o contrato real, qualidade, latência e throughput; medir operações investigativas sintéticas e posteriormente fluxo integrado. Projetar duração para 8.000 com hipóteses explícitas de taxa de investigação, correções, sobrecarga e margem; distinguir projeção de medição. Calcular horário máximo de início retroativamente a partir de 16/12 às 10h, menos janela de validação e duração projetada/medida, respeitando meta técnica de 15/12 à noite. Seguir escada D25; ajustes rotineiros dentro dos controles aprovados, consulta humana somente diante de contingência material. Não fixar limites de desempenho como resultados antes de medir.
- **R1 entre ocorrências:** considerar centro explícito confiável de outra ocorrência com identidade demonstrada; divergência em relação a um padrão cadastral apenas hipotético não constitui automaticamente conflito entre fatos. Conflitos materiais reais e ausência não demonstrada seguem AUT/QDD; não usar fallback para mascarar invalidez.
- **R2 residual:** para escalonamentos, protocolo apenas quando identificação inequívoca e permitido por PRI-04; arquivo apenas se origem determinada e permitida. Conjunto de múltiplos candidatos sem identificação única não recebe referência arbitrária; preservar demais regras e exceções.
- **Validação:** fixtures de normalização de centros; verificar modelo Ollama efetivamente local e isolamento de rede no contexto dos testes críticos existentes; snapshot financeiro fechado e estável, preferir sem WAL ativo; demonstrar investigação real por operações e casos observados, sem exigir ganho artificial. Medir envios não autorizados com verificação independente da autorização, numerador/denominador e indeterminados explícitos; rótulo escalar isoladamente não prova negativa. Registrar no 08 fatos conhecidos e incertezas da auditoria anterior.

## 8. Histórico desta revisão

- v1.0: consolidação D01–D34 para revisão independente, preservada como versão anterior.
- v1.1: esclarecimento D02/D13 (um SGBD, duas bases SQLite) e D32 (isolamento efetivo pelo mecanismo mais simples verificável), conforme solicitação expressa do candidato. Recebido parecer independente com veredito de aprovação com ressalvas não impeditivas. As propostas A–D e observações de implementação do parecer ainda não foram ratificadas por este documento. O Pacote 0 continua condicionado à autorização do candidato; liberação de 1A/1B depende dos gates de contratos e isolamento. Nenhuma implementação, instalação, commit ou publicação foi realizada.

- v1.2: ratificação final de D01–D34, aceitação dos encaminhamentos A–D e observações complementares, registro do ambiente DEV preparado pelo candidato e autorização do Pacote 0. Worktrees, contratos, benchmark, testes e integração pendentes; nenhum novo resultado medido. Versões anteriores preservadas.

## 9. Decisões operacionais do Pacote 2C (15/12/2026)

Sem alterar D01–D34. Lacuna deixa de ser lida como universal: o escopo de um trecho
depende de evidência estrutural, e a ausência de evidência nunca vale incompatibilidade.
Só trecho delimitado com protocolo ou CNPJ contradizendo o pedido sai do escopo. Auxiliar
sem protocolo nunca é identidade, e seu impedimento é interno, sem pedido de informação.
Convenção de data indeterminada é preservada como invalidez, nunca invertida. Ingestão 3,
esquema 2 e consulta 3.0. Detalhes em [14_pacote_2c_correcao_financeira.md](14_pacote_2c_correcao_financeira.md).

## Intervenção final de 15/12/2026

O candidato ratificou PI-01 a PI-06 e a revisão de PI-04 sobre identificação e
cobertura. Esta seção atualiza esses aspectos de D15 e D18. D14, D16, D21, D23,
R1, R2 e a política oficial de autorização continuam aplicáveis. O procedimento,
os testes e as versões estão no [registro da intervenção](14_pacote_2c_correcao_financeira.md#intervenção-final-pi-04).

A recuperação avalia separadamente a compatibilidade com o pedido e a hipótese
de outra ocorrência pertencer ao pagamento. Protocolo verificado agrupa as vias.
Campos íntegros em contexto de layout podem delimitar a busca. Rastro em campo
danificado e dois fatos concordantes numa mesma ocorrência justificam investigar
um vínculo. Eles não certificam identidade ou independência. Uma concordância
isolada pode manter um concorrente compatível com o pedido. Localização em
arquivo distinto, ausência de indício e coincidência lexical não resolvem um
conflito.

T1 impede a conclusão. T2 registra uma hipótese respaldada para investigação.
T3 permite documentar o risco histórico de ocorrências auxiliares delimitadas,
apenas com identidade positiva, cobertura obrigatória, ausência de incerteza
material e demais requisitos de envio. A identificação exige protocolo literal
validado ou ao menos dois critérios independentes do pedido, conjuntamente
suficientes no conjunto observável. T4 exige prova positiva de irrelevância ou
resolução. O conjunto interno independe de autorização. O Gate 1 protege a
projeção ao modelo e o Gate 2 aplica a autorização antes da decisão de envio.

**Limitação P3-B.** Históricos distintos podem produzir a mesma ocorrência após
perda de identidade. Mesmo um envio elegível com T3 pode estar incorreto em um
desses históricos. T3 registra essa limitação e nunca resolve um centro, uma
via, folha, concorrência ou conflito material ainda observável.

A intervenção de integridade aplica a PI-04 ratificada à evidência da origem.
Rastros de campos danificados e pistas de colunas sem alias ficam separados dos
fatos. Um registro XML v2 malformado só sai do bloqueio global quando o backend
demonstra sua fronteira, o contexto do layout e a incompatibilidade de data e
valor com todo o conjunto alvo, sem concorrência ou vínculo observável. O
registro conserva proveniência e, quando cabível, o risco T3. A verificação
obrigatória registra conflitos comprovados. A consulta de lacunas pode
confirmar que um XML repete integralmente uma via já verificada e registrar a
resolução daquela evidência. O backend continua responsável pelas duas
verificações de autorização.

## Decisão operacional v1.3 (16/12/2026)

Falha operacional não é decisão financeira. Impedimentos sistêmicos (orçamento, credencial,
roteamento, livro, indisponibilidade persistente de 5 falhas consecutivas) suspendem o lote;
cobrança incerta retém o pedido para conciliação; nada vira CSV de escalonamentos técnicos.
Tenacity e PyBreaker não foram adotados. O teto interno acumulado pode subir de US$ 5 para
US$ 7 apenas por registro auditável no livro, sem reinicializá-lo. Detalhes e evidências:
[15_liberacao_operacional_v13.md](15_liberacao_operacional_v13.md).
