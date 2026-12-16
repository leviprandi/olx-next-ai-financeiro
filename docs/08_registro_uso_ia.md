# Registro incremental de uso de IA — Next AI | Grupo OLX

## 13/12/2026 — Auditoria inicial dos materiais e dados

**Ferramenta.** Codex (GPT-6) no workspace local, com comandos de sistema e scripts exploratórios Ruby. O leitor web e o Firecrawl foram utilizados somente para consultar a URL pública do desafio. Nenhum arquivo, registro individual ou dado potencialmente sensível da base foi transmitido ao Firecrawl ou a outra API externa.

**Objetivo da sessão.** Produzir a auditoria técnica da base do case antes da escolha de solução, com inventário, evidências de integridade, avaliação das regras de negócio, caracterização do treino e investigação de Q01 a Q12.

**Resumo do prompt.** Ler o diagnóstico e os materiais oficiais, verificar quantitativos e problemas nas seis fontes de dados operacionais (três formatos de comprovante e três canais de pedido), examinar os cadastros e todos os exemplos de treinamento, mapear riscos e registrar evidências quantitativas. Preservar os originais, restringir a avaliação sem rótulo a características gerais, manter a base local e evitar decisões definitivas de tecnologia ou implementação. Considerar a banca de 17/12/2026 às 10h e os prazos de 16/12 às 10h (interno) e 14h (oficial).

**Análises executadas.** Integridade por SHA-256 e testes ZIP, inventário dos 2.182 membros, leitura dos documentos e das três abas cadastrais, teste estrito de XML e exploração por blocos, perfil de aridade e largura de TXT, inspeção estática de OOXML, cruzamentos por protocolo, fornecedor, centro, identidade e ID de pedido. Foram agregados os sinais textuais de integridade e distribuição, analisados os 200 rótulos e verificados exemplos de autorização, ambiguidade, vias e referências não localizadas. O relatório documenta os métodos, números e limites. [Relatório de auditoria](02_auditoria_dados.md)

**Sugestões formuladas.** Distinguir ausências de falhas de leitura, preservar proveniência e conflitos, testar explicitamente a exceção de folha, verificar identidade a partir de contexto confiável e validar convenções de saída pública. A inspeção separou candidatos físicos, registros estruturados e protocolos distintos como critérios analíticos da sessão. Contagem de linhas como sinônimo de pagamentos, fallback automático para centros preenchidos inválidos, escolha arbitrária de cópia e interpretação da frequência do treino como prevalência real foram excluídos como critérios desta auditoria. Essas decisões operacionais do assistente não são aprovação do candidato.

**Limitações encontradas.** O anexo de texto não pôde ser lido diretamente pelo ambiente; o candidato forneceu a missão em texto no chat. O arquivo da habilidade de planilhas estava inacessível e os XLSX foram inspecionados diretamente como OOXML. A primeira consulta web falhou e o Firecrawl retornou a página pública. A ferramenta Git local falhou por indisponibilidade das Command Line Tools, com checagem de caminhos e do `.gitignore` feita pelo sistema de arquivos. A leitura por blocos XML, a identificação de codificação legada e os sinais textuais são exploratórios. Não há gabarito para o conjunto de avaliação nem instrução oficial completa sobre precedência e campos de saída.

**Revisão humana pendente.** Conferir os critérios de identificação frente às exceções de centro de custo e autorização, a classificação de achados e dúvidas abertas, o tratamento de referências em escalonamento e o conteúdo apto para publicação. Revisar amostras de XML recuperado e dos casos conflitantes antes de adotar critérios futuros. Nenhuma sugestão consta como aceita ou rejeitada pelo candidato nesta sessão.

**Ações externas.** Nenhum commit, push, publicação ou comunicação foi realizado. Nenhuma dependência foi instalada, nenhum modelo ou stack do agente foi escolhido e nenhum agente foi implementado.


## 13/12/2026 — Revisões e encerramento aprovado

| Participante | Contribuição registrada | Natureza e resultado |
| --- | --- | --- |
| ChatGPT Work | Diagnóstico oficial inicial e pesquisa técnica e empresarial preliminar | Produziu insumos de requisitos, alternativas e critérios de investigação. A pesquisa continua preliminar. [Diagnóstico](01_Diagnostico_Inicial_Next_AI_OLX.md), [Pesquisa](04_pesquisa_tecnica.md) |
| Claude Chat | Parecer independente sobre requisitos, riscos e alternativas | Recomendou investigar uma referência determinística e medir o valor incremental da IA. Recomendação pendente de deliberação. [Parecer](<Parecer independente — Case Next AI (Grupo OLX).md>) |
| Codex local | Auditoria inicial e consolidação nesta missão | A entrada anterior preserva o escopo e os métodos originais. Nesta missão, corrigiu referências cruzadas, preservou scripts e cópia do diagnóstico, registrou as revisões e confirmou hashes dos artefatos preservados. A auditoria integral não foi reexecutada. [Encerramento](02_auditoria_dados.md#19-encerramento-da-auditoria-inicial) |
| ChatGPT | Revisão crítica documental, metodológica e arquitetural e coordenação | Relatou reconciliar 11 indicadores com o inventário, sem acesso direto aos arquivos financeiros. Parecer favorável ao encerramento com ressalvas. [Ressalvas](02_auditoria_dados.md#19-encerramento-da-auditoria-inicial) |
| ChatGPT Work | Revisão independente direcionada dos materiais oficiais e integridade | Relatou 2.182/2.182 arquivos conferidos, zero divergências de SHA-256 ou tamanho e integridade do ZIP e do diagnóstico. Não repetiu integralmente o processamento financeiro. Parecer favorável ao encerramento. [Revisões](02_auditoria_dados.md#19-encerramento-da-auditoria-inicial) |
| Candidato | Aprovação formal de 13/12/2026 | Aprovou encerrar a auditoria com ressalvas, a divisão flexível de responsabilidades e o método de trabalho registrado no plano. Retém a responsabilidade por decisões finais, aprovações e publicação. [Plano](00_plano_execucao.md) |

**Aprovado.** Documentos compartilhados como fonte de verdade, contratos claros, missões delimitadas e coordenação flexível com edição sem concorrência no mesmo arquivo. Encerramento com verificações futuras direcionadas. Implementação condicionada à aprovação arquitetural. Mensagens à organização e operações de publicação dependem de autorização explícita.

**Pendente.** Deliberação das regras complementares, seleção de arquitetura e stack, tratamento dos conflitos de dados, formato seguro de saída, avaliação interna e participação da IA em tempo de execução. Os pareceres são insumos de revisão e suas sugestões técnicas seguem pendentes.

**Não adotado nesta etapa.** Claude Projects como coordenador autônomo. Infraestrutura complexa de agentes, skills, hooks ou automações permanece condicionada a necessidade demonstrada.


## 14/12/2026 — Ratificação das regras de negócio

| Participante | Contribuição registrada |
| --- | --- |
| ChatGPT | Coordenou as seis deliberações, consolidou as 36 decisões e julgou criticamente o parecer independente. Confrontou o parecer com o texto oficial disponível, incluindo a observação sobre Finanças |
| Claude Chat | Revisou independentemente as regras da v0.1 e propôs ajustes e correções. O parecer não consultou diretamente o texto original da política. O confronto posterior com a política foi feito pelo ChatGPT |
| Codex, Missão 03 | Executou E2, E3, E4, E5 e E7 com foco nos exemplos rotulados. Registrou denominadores, observações e limites |
| Codex, Missão 03.1 | Inspecionou nove casos representativos, descartou a falsa divergência de valor no par verificado e preservou os três scripts da Missão 03 com README e verificação sintática |
| Candidato | Aprovou as 36 decisões preliminares e REV-01 a REV-07, aceitou as evidências complementares e ratificou expressamente a versão consolidada em 14/12/2026. A inspeção dos registros exemplificados foi realizada pelo Codex |

- **Aceitas.** As sete revisões na redação consolidada, incluindo a leitura de RN01/RN02 para Finanças, a distinção entre referências no artefato de avaliação e no rascunho e a precedência que exige conjunto comprovadamente delimitado para negativa geral.
- **Aceitas em parte ou sob condição.** A recuperação verificável foi aprovada conceitualmente, com critérios técnicos sujeitos a testes. A meia unidade de precisão foi aceita como hipótese experimental. A comparação incremental de IA em AVL-04 continua condicionada ao prazo e à preservação dos entregáveis obrigatórios.
- **Não adotadas.** A aceitação automática das sugestões do parecer, a adoção de tolerância monetária universal com base na amostra e a interpretação de REV-02 como autorização de transferir dados. A ratificação não concede aprovação de arquitetura, tecnologia ou implementação.

[Regras ratificadas](03_regras_negocio.md) · [Errata e evidências](02_auditoria_dados.md#20-errata-de-14122026--leitura-de-centavos-com-sinal) · [Scripts da Missão 03](auditoria/scripts/missao_03/README.md)

## 14/12/2026 — Pesquisas, arquitetura, revisão independente e autorização de engenharia

| Participante | Contribuição registrada |
| --- | --- |
| ChatGPT / pesquisa aprofundada | Pesquisas de modelos locais e alternativas externas/híbridas, arquitetura agentiva e engenharia de dados; análises documentais, sem benchmark local ou resultados experimentais novos |
| ChatGPT coordenação | Quatro rodadas D01–D34, consolidação v1.0, correção D02/D13 e simplicidade D32 na v1.1, análise crítica do parecer e consolidação v1.2; preparação da missão do Pacote 0 |
| Claude Chat | Revisão independente final dos documentos 05/03/00, política e layouts: aprovado com ressalvas não impeditivas; sem acesso direto ao portal, README, auditoria 02, pesquisas ou conversa de coordenação. Encaminhamentos A–D e observações registrados no 05 v1.2 |
| Candidato | Ratificou as 34 decisões, encaminhamentos do parecer e autorizou Pacote 0 às 16h44. Preparou a conta DEV devprojeto, verificou permissões e operação dos agentes, inicializou Git com commit vazio; worktrees pendentes |

**Privacidade e evidência histórica.** A auditoria e Missões 03/03.1 usaram Codex no workspace local sobre dados do case. A afirmação anterior sobre não transmissão ao Firecrawl ou outra API externa registra a informação disponível à época; execução local de comandos não comprova inferência local nem permite determinar quais conteúdos, se algum, foram encaminhados ao serviço de inferência do agente de programação. Não há auditoria de tráfego ou comprovação independente de ausência ou ocorrência de exposição específica. Da ratificação em diante, os agentes de programação trabalham exclusivamente na conta DEV sem acesso aos dados privados, segundo as verificações relatadas pelo candidato. Inferência do agente financeiro e execução real locais, sem transmissão de registros a serviços externos. Relatórios para agentes externos minimizados e revisados.

**Estado:** arquitetura encerrada; nenhum benchmark, teste de implementação, worktree ou integração novos comprovados. A preparação inicial relatada não é auditoria completa. As versões originais e os pareceres permanecem preservados. Modelos de programação escolhidos pelo candidato: GPT-6.2 Sol Medium e Claude Sonnet 5.5 Medium; níveis superiores somente quando necessário. Não confundir com modelos financeiros ainda a selecionar. A autorização do Pacote 0 não equivale a autorização de publicação, pushes ou transmissão de dados.

## 14/12/2026 — Engenharia sintética do Pacote 0

O Codex preparou o ambiente Python 3.14 e os contratos compartilhados, validou
os mocks e executou inferência Ollama local com casos sintéticos. O candidato
autorizou os commits locais das atividades do pacote no repositório OLX.
Para o benchmark foram usados pesos públicos e servidor em loopback com cloud
desativada, sem login. O congelamento da base rotulada e o benchmark de
desenvolvimento foram preparados para execução privada pelo candidato.
Os resultados, ajustes do oráculo, limitações e comandos de reprodução são
registrados no [relatório de experimentos](06_experimentos.md).

## 14/12/2026 — Engenharia sintética do Pacote 1A

O candidato autorizou o trabalho na branch `codex/pacote-1a` e os commits
locais. O Codex usou os contratos do Pacote 0 e as referências autorizadas
para implementar e testar os adaptadores, a base SQLite e a recuperação.
O desenvolvimento e a sonda de latência usaram somente fixtures sintéticas.
O candidato executará os diagnósticos privados quando autorizado.
[Evidências e limitações](09_pacote_1a_dados.md).

## Pacote 2 — Integração e avaliação sintética

Codex integrou os históricos dos Pacotes 1A e 1B, a recuperação SQLite e a
política determinística. O Ollama local reutilizou o Qwen 9B da DEV para a
confirmação semântica congelada e a medição operacional separada. A rodada
operacional inclui uma rejeição de schema provocada em fixture para medir a
correção. Os resultados observados e as limitações estão no
[relatório do Pacote 2](11_pacote_2_integracao.md). As execuções privadas
continuam reservadas ao candidato. Não houve acesso a originais nem gastos
adicionais.

## 14/12/2026 — Autorização e execução sintética do Pacote 2B

O candidato aprovou integralmente a missão corretiva, a branch independente
e os commits locais derivados do Pacote 2. Informou à DEV apenas o diagnóstico
sanitizado da falha de referência sem fuso no CSV. Codex confrontou os layouts
disponíveis com os adaptadores e reuniu regressões e comandos no
[roteiro 2B](12_pacote_2b_retomada.md). A preparação e os testes usam arquivos
sintéticos. A validação dos dados e a conferência independente das
autorizações cabem ao candidato na conta pessoal. Pacote 3 e E02 seguem
bloqueados no escopo desta missão.

## 14/12/2026 — Correção pontual do EML no Pacote 2B

O candidato autorizou a correção a partir de `5919b84` e informou apenas
resultados agregados. O preflight havia validado o snapshot financeiro,
3.000 CSV, 3.000 Slack, 6.000 identidades e 200 rótulos. Na conferência EML,
houve 0/2.000 correspondências exatas e 2.000/2.000 ao ignorar caixa. Codex
ajustou essa comparação, preservou o ID canônico e adicionou regressões
sintéticas para diferenças de caixa, correspondência exata, divergências e
colisões. Foi usado o procedimento de kit completo do Pacote 2B. A retomada
privada continua a cargo do candidato. Pacote 3 e E02 seguem suspensos.

## 15/12/2026 — Pacote 2C (correção financeira consolidada)

O candidato autorizou a missão A1–A11 e os commits locais. Claude Code analisou
o bloqueio generalizado (lacunas sem campos tratadas como desconhecidas),
implementou a classificação estrutural de lacunas, o confronto de auxiliares, a
normalização temporal e do Excel, a identidade EML e o ajuste de via, e integrou
o agrupamento. Os testes sintéticos novos e a verificação local foram
executados por Claude Code. A auditoria independente é do Codex, em leitura. A
execução privada continua a cargo do candidato, que revisa as autorizações
manualmente. Nenhum dado oficial foi acessado.

## 15/12/2026 — Intervenção final PI-04

Codex implementou e verificou na DEV a delimitação da identidade observável,
com testes sintéticos de escopo, vínculo, qualidade, autorização e investigação.
O candidato ratificou as condições de T3 e compartilhou resultados privados
agregados para contextualizar o gate. Claude Code Opus Alto tem atribuição
exclusiva de auditoria independente do commit congelado. O parecer e o hash
integram o fechamento da intervenção. A execução com dados reais segue
restrita ao candidato na conta pessoal.

## 15/12/2026 — Integridade das evidências PI-04

Codex reproduziu na DEV os defeitos do candidato reprovado e implementou a
preservação localizada dos rastros, a delimitação contextual e a verificação
de evidência por consulta. A verificação integrada usa SQLite real e fixtures
sintéticas, com os resultados do modelo simulado separados da execução local
do Qwen. O Claude Code foi usado para preflight operacional e tem atribuição
exclusiva de auditoria independente do hash congelado. Na DEV são usados
código e fixtures sintéticas. O candidato executa a validação privada.

## PI-R v1.1 — resolução contextual e contingência

O Codex implementou e verificou o candidato em DEV com fixtures sintéticas. A ratificação de 15/12/2026 condiciona a entrega à auditoria independente por modo com Claude Code e à avaliação posterior pelo candidato. A base reprovada PI-04 e os reprodutores históricos ficam preservados. O [registro técnico](15_pi_r.md) descreve a cobertura, o risco residual, a restrição operacional e os comandos de reprodução.

### Atendimento contextual em DEV (15/12/2026)

Codex implementou a decisão por evidências observáveis com fixtures sintéticas e o Qwen local em loopback. Claude Code Opus, esforço alto, recebe o candidato congelado para uma auditoria final independente. O perfil mantém as três decisões e a execução do runner em DEV. [Registro técnico](17_atendimento_contextual.md)

## 16/12/2026 — Missão Evidências v1.1 em DEV

**Codex (GPT-6).** Leu integralmente a missão e o prompt de referência
a partir dos anexos do candidato. A solicitação de exemplo do prompt
foi tratada como dado de simulação. Os arquivos foram observados como
regulares, de `devprojeto`, com os seguintes SHA-256.

- Missão `1147e47fb6e14f3afc3bb4bc5e70cc3d20f116cdcda84f22b03feda4a4996457`.
- Prompt de referência `9ff510fabb92cde254833e1f386d272ef23c6ea6ac41cf79ebbe38fbcd3ac20e`.

A consulta web foi restrita às páginas públicas do OpenRouter. A
análise de código, FTS5, regressões e sondas usou apenas o histórico de
engenharia e fixtures sintéticas. Nenhum prompt foi carregado em um
runtime financeiro. As medições anteriores que usaram ferramentas
simuladas permanecem evidência preliminar. [Experimentos e resultados](06_experimentos.md#missão-evidências-v11--preflight-dev-de-16122026)

**DeepSeek e Claude Opus.** O preflight não passou. DeepSeek não foi
invocado. Claude Code foi consultado somente por versão, ajuda e estado
local de autenticação, sem iniciar a auditoria por Opus. Para esta
missão, houve zero chamadas pagas, US$ 0,00 de dispêndio no OpenRouter e
nenhum parecer independente. A chave dedicada teve somente metadados
e permissões checados. Nenhum dado oficial ou privado foi acessado ou
transferido. Nenhum lote ou publicação foi iniciado.

**Versionamento.** Os adendos e esta consolidação ficaram em patch
verificado contra `66e27a7bd6c9ea08a30a4b4db892216055381c0e`.
A sessão não tinha escrita na worktree contextual nem nos metadados
do Git compartilhado. Nenhum commit novo foi criado.

### Retomada autorizada em 16/12/2026

O candidato autorizou permissões pontuais de escrita para a worktree
isolada e seus metadados Git e consultas HTTPS públicas ao OpenRouter.
Confirmou que a execução autenticada ficaria sob sua responsabilidade
no Terminal da conta devprojeto. O Codex integrou a busca documental,
o adaptador nativo, o controle de gasto e a reprodução com transporte
simulado. O exercício preservou o atendimento contextual histórico em
66e27a7bd6c9ea08a30a4b4db892216055381c0e como base de engenharia.
Os arquivos comuns conservaram as regras oficiais e o histórico das
decisões revogadas.

Claude Code 2.1.347 confirmou autenticação Pro local em subprocesso
protegido. A prova de escrita foi feita com arquivo temporário, excluído
após a verificação. Nenhuma auditoria por Opus foi iniciada. A chave
financeira, dados oficiais, originais privados e rótulos ficaram fora
da execução do Codex. Nenhuma inferência foi feita no OpenRouter e o
gasto efetivo foi US$ 0,00. O candidato permanece responsável por
executar e compartilhar apenas o recibo sintético agregado.
[Reprodução, métricas e pendências](06_experimentos.md#retomada-com-orçamento-simulado-e-execução-autenticada-separada)

### 16/12/2026 — Intervenção focalizada v1.2

O candidato autorizou uma janela delimitada para corrigir bloqueios
observados na v1.1, preservar o livro global de US$ 5 com a reserva de
auditoria e validar em DEV sintético. Codex trabalhou a partir de
435c9d95d0b789db32a6203a8f0eac76daef268e, em worktree isolada, com
consultas públicas às referências de protocolo. O desenvolvimento e
as regressões usaram transporte simulado, sem leitura da credencial.
O candidato executa o runtime autenticado no Terminal DEV. Ensaios
autenticados e opinião independente são registrados pelos respectivos
recibos agregados, sem publicar dados, prompts ou raciocínio bruto.
[Experimentos e escopo](06_experimentos.md#missão-v12--intervenção-focalizada-final)

### 16/12/2026 — Liberação operacional v1.3

O candidato autorizou a missão e, depois, o complemento estratégico (teto de US$ 7, avaliação dos
200 e lote condicionado). Claude Code (Sonnet 5.5, capacidade já disponível) trabalhou na
worktree isolada derivada de 4a6908c6427aaa62df52cf357d45520abf1bfe9f: proteção A1, correção M3,
conferência M4 somente leitura, rastreabilidade, teto financeiro e execução privada. Testes
com transporte simulado, sem leitura de credencial, sem chamadas ao OpenRouter, sem dados
oficiais e sem push. O parecer independente da v1.2 vale para o commit 4a6908c; as alterações
da v1.3 foram verificadas apenas pelos testes deste registro e ainda não por auditoria
independente.
[Relatório](15_liberacao_operacional_v13.md)

### 16/12/2026 — Finalização do candidato

Claude Code deixou as correções de parsing, normalização e recuperação, além do diagnóstico
de falsa unicidade. O candidato rejeitou excluir rivais por campos genuinamente desconhecidos.
Codex manteve o teste original, restringiu a contraprova por origem, adicionou testes sintéticos
e integrou a opção `--sem-investigacao-llm` à auditoria e à identidade do checkpoint. A aprovação
para uso do perfil no lote pertence ao candidato. A sessão conferiu Ruff e a comparação de
caches com exemplos sintéticos. Pytest, os replays privados, a equivalência dos caches reais e
a avaliação dos 200 ficaram no roteiro do Terminal do candidato. A sessão não usou credenciais
nem fez chamadas ao provedor. [Roteiro de validação](18_validacao_candidato_final.md)

### 16/12/2026 — Validação final e interrupção controlada

Claude Code rodou `uv sync --locked`, Pytest, com 792 aprovados e 1 pulado, Ruff check e Ruff
format em ambiente temporário com Python 3.14.11 fixado. O sandbox da sessão bloqueou
`~/.local/state` e `~/.local/share/uv`. Por isso, a comparação dos caches reais, a avaliação
rápida, o replay e os lotes ficaram com o candidato. A correção acrescentada converte o Ctrl-C do
operador em suspensão `interrompido`, com relatório e CSV `.PARCIAL`. Um teste sintético cobre a
retomada sem reenvio. A sessão não acessou credenciais nem chamou o provedor.

### 16/12/2026 — Liberação do candidato final

A comparação dos caches de recuperação mostrou que a otimização do índice documental não
reproduzia a versão de referência. A tokenização por espaço simples não separava quebras de
linha. Claude Code reverteu só esse arquivo. Claude Code também escreveu o roteiro de
conferência independente das autorizações (`scripts/conferir_autorizacoes.py`). O roteiro
reaplica as regras de folha e de área dona sem a política do agente e classifica as abas pelo
leitor cadastral da ingestão. O candidato rodou a avaliação integrada e a conferência no
ambiente privado. Os agregados estão na [entrega final](19_entrega_final.md). A sessão de IA
não acessou credenciais, dados privados nem o provedor. A auditoria do repositório não achou
segredos, bases, rótulos, logs nem dados pessoais versionados. O handoff interno, que tinha
caminhos locais, saiu da árvore versionada.
