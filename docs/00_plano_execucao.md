# Next AI — Grupo OLX | 00 — Plano de execução

## Adendo de 16/12/2026 — Missão Evidências v1.1

O candidato autorizou uma janela de 75 minutos corridos em DEV na conta
`devprojeto`, só com fixtures sintéticas. O primeiro registro de início
foi às 01h47m47 de São Paulo, com limite nominal às 03h02m47. A divisão
prevista era de 10 minutos de preflight, 40 de implementação e ensaios e
25 para uma auditoria independente, por Claude Opus com esforço Alto e
pela assinatura existente. O primeiro preflight foi bloqueado. Na retomada,
o candidato autorizou separar a implementação e os ensaios simulados da
execução autenticada em seu Terminal DEV. A liberação depende do preflight
autenticado, do ensaio real e da auditoria. [Resultados](06_experimentos.md#missão-evidências-v11--preflight-dev-de-16122026)

O candidato deve produzir as três ações oficiais em simulação, com
identificação contextual por evidências observáveis e autorização
independente pelo backend. Ficam revogados como critérios ou entregas
desta missão PI-04, PI-R, T1–T4, admissões residuais, bloqueio global por
órfãos, certificação universal e triagem como saída única. O histórico e
os pareceres anteriores permanecem registrados.

A prioridade anterior de StepFun foi substituída pela preferência
condicional por DeepInfra para DeepSeek V4.1 Flash 1214 via OpenRouter.
A configuração da retomada fixa o ID versionado
deepseek/deepseek-v4.1-flash-1214 e o endpoint deepinfra/fp8, após a consulta
pública de catálogo e ZDR. A continuação de ferramenta e a cobrança exigem
verificação autenticada. O roteamento usa parâmetros de privacidade e
tem fallback automático desabilitado. O teto de US$ 5 é global e inclui preflight,
ensaios, auditoria e etapas futuras especificamente autorizadas. Dados
oficiais ou privados, incluindo derivados e pseudonimizados, ficam fora
da execução e de qualquer transferência externa. Lote, envio real,
merge, push e publicação continuam fora da autorização.

A meta de 10h e o prazo oficial de 14h permanecem referências em São
Paulo. A projeção com a janela DEV completa, 60 minutos de validação
privada e preparação, 2 horas de revisão e margem de 20% sobre o
processamento exigiria 39,46 pedidos/min para 10h ou 19,61 pedidos/min
para 14h. São requisitos de planejamento. A execução do lote depende de
autorização própria e de capacidade verificada.

**Atualização de 14/12/2026 (São Paulo).** Diagnóstico concluído. Auditoria concluída com ressalvas e errata. Regras de negócio v1.0 definitivamente ratificadas. Arquitetura D01–D34 ratificada; revisão independente encerrada com ressalvas aceitas. Pacote 0 autorizado pelo candidato em 14/12 às 16h44. Preparação inicial DEV concluída conforme relato; veja o estado de engenharia do Pacote 0 na seção 8.

## 1. Divisão flexível de trabalho

| Ferramenta | Responsabilidade principal aprovada |
| --- | --- |
| ChatGPT | Coordenador, arquiteto, mentor e revisor crítico |
| ChatGPT Work | Pesquisa técnica e empresarial, análise e produção de entregáveis |
| Claude Code Desktop convencional, em modo Local | Engenharia de software |
| Codex local | Engenharia, experimentação e auditoria |
| Claude Chat | Pareceres independentes |

Codex e Claude Code podem alternar funções conforme a necessidade. Designar um editor por arquivo ou módulo em cada janela, com contratos e caminhos delimitados quando o trabalho ocorrer em paralelo. O candidato mantém a responsabilidade pelas aprovações, decisões finais e publicação.

Usar os documentos compartilhados como fonte de verdade, com instruções compartilhadas, contratos claros e missões delimitadas. Claude Projects como coordenador autônomo fica fora do método adotado nesta etapa. Infraestrutura de agentes, skills, hooks ou automações depende de necessidade demonstrada.

## 2. Documentação compartilhada

| Caminho | Estado e finalidade |
| --- | --- |
| [docs/01_Diagnostico_Inicial_Next_AI_OLX.md](01_Diagnostico_Inicial_Next_AI_OLX.md) | Diagnóstico histórico e atualização de estado. A versão exata auditada está em [docs/auditoria/diagnostico_original.md](auditoria/diagnostico_original.md) |
| [docs/02_auditoria_dados.md](02_auditoria_dados.md) | Evidências, contagens, encerramento com ressalvas, errata e verificações complementares |
| [docs/03_regras_negocio.md](03_regras_negocio.md) | v1.0 ratificada em 14/12. A v0.1 e a candidata à ratificação foram preservadas em [docs/historico/](historico/) |
| [docs/04_pesquisa_tecnica.md](04_pesquisa_tecnica.md) | Pesquisa preliminar de alternativas e limites |
| docs/05_decisoes_arquiteturais.md | Arquitetura ratificada; v1.2 registra autorização e encaminhamentos do parecer. Contratos mínimos a implementar no Pacote 0 |
| docs/06_experimentos.md e docs/07_avaliacao_resultados.md | Experimentos e avaliação incrementais; benchmark no Pacote 0 |
| [docs/08_registro_uso_ia.md](08_registro_uso_ia.md) | Registro incremental por contribuição, revisão humana e aceites |
| [docs/auditoria/](auditoria/) | Inventário, diagnóstico histórico e scripts exploratórios. Evidências locais, separadas da implementação futura |
| `Data/base_candidato.zip` | Original privado. Excluir do repositório público e verificar o histórico quando o Git estiver preparado |

A estrutura vigente usa `docs/` e `Data/`. A preparação segura do Git e do `.gitignore` exige uma etapa própria antes da publicação.

## 3. Cronograma e dependências

| Data (BRT) | Meta | Condição |
| --- | --- | --- |
| Seg 14/12 | Arquitetura encerrada; Pacote 0 e início da engenharia após gates | Contratos mínimos, preparação compartilhada, benchmark imediato e worktrees |
| Ter 15/12 à noite | Meta de conclusão técnica, incluindo avaliação, correções e geração das 7.800 predições | Validar integridade, segurança, execução e oito itens obrigatórios |
| Qua 16/12, 10h | Publicação interna pretendida | Revisão final e autorização explícita do candidato |
| Qua 16/12, 14h | Prazo oficial | Envio pelo canal oficial, após autorização |
| Qui 17/12, 10h | Banca | Apresentação de até 10 slides, 15 minutos de apresentação e 10 de perguntas |

A conclusão técnica e a publicação interna são metas. O prazo oficial de 16/12 às 14h e a banca de 17/12 às 10h permanecem fixos. A janela até a publicação é curta e inclui aprovação arquitetural, engenharia, avaliação e execução do lote. Priorizar os oito itens obrigatórios e as verificações críticas de segurança. Reduzir ou adiar a comparação adicional de AVL-04 se ela comprometer a entrega, registrando a justificativa.

## 4. Gates de aceite propostos
A) Auditoria: docs oficiais e formatos lidos; origem e contagens verificadas; inconsistências e riscos quantificados; Q01–Q12 respondidas/classificadas; dados originais intactos.
B) Arquitetura: decisão ratificada por Levi; alternativas simples e complexas comparadas; contratos e política verificáveis; critérios e protocolo de avaliação antes de ajuste.
C) Candidato executável: lê fontes necessárias, preserva proveniência, interpreta solicitações com IA conforme o desafio, identifica candidatos, decide entre 3 ações, fundamenta e gera rascunhos no contrato oficial. Não envia efetivamente documentos salvo se a organização exigir e houver autorização.
D) Validação: testes de formatos/defeitos/regras; nenhum envio não autorizado observado nos testes críticos (não é garantia universal); métricas da amostra rotulada com denominadores; avaliação sintética separada; análise de erros e limite dos rótulos, sem inventar acurácia dos 7.800.
E) Lote e repositório: 7.800 IDs elegíveis exatamente uma vez, sem IDs de treino, colunas e enum corretos, campos de acordo com o treino e política, integridade e segurança das saídas; custos medidos e projeções com hipóteses; execução limpa desde o zero; oito itens obrigatórios presentes. Não incluir base, segredos, dados pessoais, caches ou versões históricas que os contenham. Revisão independente única e correção pelos responsáveis.
F) Publicação: Levi aprova, verifica repo público e envia pelo e-mail original antes do prazo.

## 5. Controle de escopo e tempo
- Essencial (P0 do planejamento, não arquitetura): oito artefatos oficiais, seis regras, execução fim a fim, predições completas, testes, custos e defesa.
- Melhoria condicionada: quando referência estiver funcional, selecionar no máximo 1–2 melhorias com base em falhas mensuradas, segurança e tempo restante.
- Fora de escopo inicial: UI, dashboards, cloud deployment, integrações reais de envio, fine-tuning, arquitetura multiagente e infraestrutura de produção — só reavaliar se a evidência mostrar benefício necessário ao case.
- Teste de lote cedo: tempo sequencial teórico de 7.800 * 1 s = 2h10; de 5 s = 10h50, antes de overhead/retries. Não são previsões de performance. Medir throughput real, custo, percentis e falhas, e antecipar o lote. Decidir concorrência/batching somente dentro das regras, limites e orçamento aprovados.
- Avaliação: os 200 rótulos já foram examinados na auditoria e nas verificações de regras; documentar a exposição. Reservar parte para avaliação interna antes de otimizar, agrupando casos quase duplicados ou correlatos quando possível. Não afirmar que amostra previamente examinada é cega. Casos sintéticos/adversariais complementam, não substituem desempenho real. Os 7.800 são avaliação oficial não rotulada; não inventar sua acurácia.
- Valor: horas economizadas = volume * tempo manual médio - tempo residual de revisão/escalonamento/operação, com unidades coerentes. Parâmetros não fornecidos devem ser declarados hipotéticos. Não transferir números de fornecedores para a OLX.
- Aprendizado: ao fim da deliberação e de cada pacote relevante, explicação didática breve de problema, método, alternativas, limites, evidências e defesa para Levi.

## 6. Estado e restrições vigentes

O diagnóstico está concluído. A auditoria foi encerrada com ressalvas em 13/12, com errata pontual de 14/12. O parecer crítico independente do Claude e as verificações complementares das Missões 03 e 03.1 foram concluídos. Em 14/12, o candidato ratificou expressamente as 36 decisões e REV-01 a REV-07 na v1.0. A pesquisa 04 permanece como insumo preliminar. Pesquisas complementares e quatro rodadas concluídas; revisão independente final aprovada com ressalvas aceitas. O candidato autorizou o Pacote 0 às 16h44. As decisões vigentes estão no documento 05 v1.2; nenhum resultado de benchmark foi medido ainda. [Auditoria e errata](02_auditoria_dados.md) · [Regras ratificadas](03_regras_negocio.md)

A implementação do Pacote 0 está autorizada; 1A/1B dependem de contratos e segurança, conforme D33. Mensagens à organização, commits por agentes, pushes e publicações dependem de autorização explícita. Manter o ZIP e os arquivos financeiros no ambiente local. Dados individuais ou sensíveis ficam fora de serviços externos e dos artefatos públicos.

## 7. Estado operacional em 14/12/2026 às 16h44

Conta DEV `devprojeto` preparada pelo candidato, sem administração, sem OneDrive, pasta pessoal 700 e acesso negativo à Data original reportado. Agentes operacionais e testes de arquivo vazio concluídos segundo relato; Git com commit inicial vazio, worktrees pendentes. Não repetir preparação nem criar isolamento adicional sem problema concreto. Código, docs autorizadas e fixtures sintéticas em `/Users/devprojeto/Projetos/OLX_Case_NextIA_Financeiro`; dados e processamento real exclusivamente na conta pessoal. Comandos privados executados pelo candidato após revisão do código; retornar somente diagnósticos agregados minimizados. Ver D32.

Pacote 0: Codex (GPT-6.2 Sol Medium, preferência aprovada) prepara contratos mínimos incluindo IdentificationResult, ambiente, fixtures, benchmark e integração compartilhada; Claude Code (Sonnet 5.5 Medium, preferência aprovada) aguarda contratos para 1B. Congelar split localmente antes de calibração. Benchmark sintético imediato, depois amostra de desenvolvimento privada; medir/projetar janela do lote. Pacotes 1A/1B paralelos após gate, 2 integração, 3 lote, 4 entrega. Falsa ambiguidade tratada no 1A antes da avaliação integrada. Sem novas pesquisas ou revisões arquiteturais. As metas de prazo continuam condicionadas a medições reais.


## 8. Execução do Pacote 0

Os contratos compartilhados e mocks da modalidade sintética estão na árvore de
código. Benchmarks locais preliminares medidos no Mac da conta DEV, com
trilha de configuração, qualidade, desempenho e projeções em
[06_experimentos.md](06_experimentos.md). O setup foi reproduzido com o lockfile
e os testes de contrato passaram. As referências, worktrees e o estado dos gates
constam no fechamento do Pacote 0. A execução dos Pacotes 1A/1B depende de
autorização do candidato. O split e o benchmark de desenvolvimento estão
preparados para execução privada. A confirmação técnica do lote oficial
continua nos gates posteriores.

## 9. Execução do Pacote 1A

As três referências oficiais foram adicionadas em `82a35c2`. A implementação
do Pacote 1A fornece ingestão versionada, base financeira em leitura, recuperação
e cobertura pelos contratos do Pacote 0. Os testes sintéticos verificam a
relevância das lacunas e a preservação de concorrentes. A conferência dos
layouts reais, a execução do diagnóstico em desenvolvimento e a validação
integrada de IDP-06 seguem nas respectivas janelas autorizadas.
[Interfaces, evidências e comandos privados](09_pacote_1a_dados.md).

## Pacote 2B — Aprovação da rodada corretiva

Em 14/12/2026, o candidato aprovou integralmente a missão corretiva e os
commits locais. A base técnica é o Pacote 2 em `9a2b9af`. A missão cobre
compatibilidade estrutural, diagnóstico prévio, reutilização condicional do
snapshot e retomada privada. O [roteiro 2B](12_pacote_2b_retomada.md) registra
a inspeção, o procedimento e os gates. Pacote 3 bloqueado até conclusão e
aprovação expressa da validação privada. E02 permanece suspenso.

## Pacote 2C — Correção financeira consolidada

Em 15/12/2026, o candidato aprovou a missão. Claude Code implementa e integra o
agrupamento na branch `claude/pacote-2c` a partir de `eaa66ac`. Codex audita só
em leitura e o candidato recebe uma única transferência após a auditoria
favorável. Pacote 3 bloqueado e E02 suspenso. Detalhes, versões e roteiro:
[Pacote 2C](14_pacote_2c_correcao_financeira.md).

## Intervenção final — PI-04

A missão ratificada em 15/12/2026 substitui os mandatos de implementação 2C e
2D. Codex atua na DEV como editor único e Claude é auditor independente do hash
congelado. A transferência depende de parecer favorável. O [roteiro PI-04](14_pacote_2c_correcao_financeira.md#intervenção-final-pi-04)
exige snapshot novo, partição 120/80 preservada, gate determinístico nos 120
casos e amostra integrada antes da avaliação completa. E02 segue suspenso e o
Pacote 3 depende de autorização expressa após a validação privada.
