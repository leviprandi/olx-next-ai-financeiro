# Next AI — Grupo OLX | 03 — Regras de negócio e critérios de avaliação

## Adendo de 16/12/2026 — Premissa contextual da Missão Evidências v1.1

RN01–06, R1, R2 e PRI continuam aplicáveis. A identificação contextual
considera as evidências disponíveis e materialmente relacionadas ao
pedido. A recuperação estruturada e documental é obrigatória para
concluir envio simulado. Concorrentes plausíveis continuam em análise
independentemente de permissões. O backend decide, com autorização
independente pelo cadastro. Conflito material de identificação ou
autorização impede envio enquanto pendente, inclusive após selecionar
a via. O fallback de RN02 exige ausência demonstrada no original. Um
registro sem vínculo observável não bloqueia globalmente o atendimento.
O risco residual aceito se restringe à perda histórica que deixa o
defeito inobservável. Evidência existente que a busca deixa de encontrar
permanece uma falha de recuperação.

Ficam expressamente revogados como critérios normativos desta missão
os mecanismos históricos de PI-04 e PI-R, T1–T4, admissões residuais,
bloqueio global por órfãos e certificação universal. A triagem sem
envio deixa de ser a entrega prevista. As três ações oficiais
permanecem exigidas. Envio é predição e rascunho em DEV.

A escolha de DeepSeek V4.1 Flash 1214 via OpenRouter para DEV sintético
é condicionada ao preflight, com DeepInfra preferencial em substituição
à prioridade anterior de StepFun. O catálogo e a lista ZDR qualificaram
deepinfra/fp8 para a configuração única da retomada, com o ID versionado
deepseek/deepseek-v4.1-flash-1214 e fallback desabilitado. A operação real
ainda depende de validação. O teto global de US$ 5 e a janela DEV de 75 minutos a
partir de 01h47m47 de São Paulo são restrições da missão. A autorização
exclui acesso e transferência de dados oficiais ou privados, inclusive
derivados e pseudonimizados, e execução do lote. [Plano](00_plano_execucao.md#adendo-de-16122026--missão-evidências-v11)

**Versão:** v1.0 — ratificada em 14/12/2026. Preserva a v0.1 como registro histórico.
**Estado:** v1.0 ratificada expressamente pelo candidato em 14/12/2026, com 36 decisões e sete revisões (REV-01 a REV-07). AVL-04 permanece condicionada ao prazo. Etapa de regras de negócio encerrada. Arquitetura e implementação aguardam autorização.
**Escopo:** contrato de comportamento e avaliação, sem selecionar arquitetura, stack, modelos ou algoritmos definitivos; não autoriza implementação, publicação ou comunicação externa.

## 1. Fontes e hierarquia

- Política oficial `politica_atendimento.md`, regras 1–6 e formato de resposta; `dicionario_layouts.md`; `README.md` oficial da base (não confundir com o futuro README do repositório).
- Portal oficial do desafio, https://public-html-3cbcc7.netlify.app/ , conforme diagnóstico e auditoria: requisitos, entregáveis, avaliação e prazos.
- `01_Diagnostico_Inicial_Next_AI_OLX.md`, `02_auditoria_dados.md` (especialmente §§5–11 e 19), `00_plano_execucao.md` e `08_registro_uso_ia.md` vigentes. Pesquisa preliminar e parecer independente anterior são insumos, não decisões ratificadas.
- Deliberações 01–06, parecer crítico independente do Claude sobre a v0.1, revisões REV-01–REV-07 aprovadas, relatórios do Codex das Missões 03 e 03.1 (recebidos na conversa de coordenação). A inspeção 03.1 é evidência relatada, não verificação independente pelo ChatGPT.

As regras oficiais são exigências. As decisões abaixo são interpretações e controles complementares aprovados nas deliberações e revisões, ratificados em 14/12/2026; não são exigências adicionais da OLX. Resultados exploratórios não medem desempenho do agente. Diante de conflito ou lacuna, registrar e não alterar silenciosamente decisões aprovadas.

## 2. Requisitos oficiais de referência

| ID | Regra oficial (síntese da política original) |
|---|---|
| RN01 | Folha (`CC-RH-02`): enviar somente a RH ou Finanças; outras áreas, escalar. |
| RN02 | A área dona do centro de custo do pagamento pode receber; outra área, escalar. Se o comprovante não traz centro, usar o centro padrão do fornecedor. |
| RN03 | Pagamentos diferentes plausíveis: perguntar data ou valor antes de enviar. Mesmo identificador significa mesmo pagamento; entre vias, vale a mais recente (2ª via). |
| RN04 | Na resposta, nunca mostrar conta completa; máximo de quatro últimos dígitos; omitir código de barras. |
| RN05 | Nenhum registro correspondente: escalar; não inventar nem aproximar um registro. |
| RN06 | Informação insuficiente para identificar: perguntar data ou valor. |

Resposta em português, cordial, objetiva, até cinco linhas: em envio, citar fornecedor, data e valor; em pergunta, indicar o que falta; em escalonamento, avisar que o Financeiro retornará. A política observa que Finanças não é solicitante no exercício, exceto na folha. A base é fictícia, inclusive CNPJs intencionalmente inválidos; não republicá-la. O portal exige 7.800 predições e seis colunas; o README interno menciona processar 8.000 pedidos e utiliza caixa baixa. O gabarito real tem cinco colunas e não inclui rascunho (auditoria §8).

## 3. Bloco 01 — Identidade e autorização (AUT)

**AUT-01 — Identidade pelo cadastro.** Resolver CSV por e-mail, Slack por ID e EML por endereço From, vinculando ao cadastro de solicitantes e utilizando a área cadastrada. Identificador desconhecido, ambíguo ou metadados de identidade conflitantes: escalar. Alegações no texto livre não alteram permissões. A correspondência cadastral na base sintética não prova autenticação real; produção exigiria contexto autenticado.

**AUT-02 — Centro de custo efetivo.** Usar centro explícito válido; normalizar somente representação inequívoca. Se ausência original for demonstrada no registro, usar o padrão cadastral conforme RN02, com identidade do fornecedor e centro verificáveis. Vazio causado por falha de leitura ou centro explicitamente inválido não constitui ausência legítima. Investigar outras ocorrências confiáveis do mesmo protocolo, com atributos concordantes e proveniência; não ocultar conflitos. Sem evidência suficiente, autorização indeterminada. Critérios técnicos de recuperação e fallback serão especificados e testados (REV-06); não há evidência rotulada de envio dependente de fallback nos 130 pares examinados.

**AUT-03 — Folha.** Aplicar a exceção a pagamentos efetivamente associados a `CC-RH-02`: RH e Finanças permitidos; outras áreas, escalar. Não classificar folha apenas pela palavra no texto. Centro indeterminado não permite presumir que seja ou não folha. A exceção não concede acesso geral a Finanças; ver OPR-06.

**AUT-04 — Negação por padrão.** Distinguir autorização permitida, negada e indeterminada. Somente permissão demonstrada fundamenta envio. Identidade desconhecida ou pagamento identificado com autorização negada/indeterminada: escalar. Pagamento ainda indeterminado: aplicar OPR-02, distinguindo esclarecimento útil de impedimento interno. Não equiparar falta de identificação à falta de autorização.

**AUT-05 — Identificação independente da autorização.** Não filtrar candidatos de modo a transformar ambiguidade em falsa identificação única. Pedir esclarecimento sem divulgar informações protegidas, quando útil conforme OPR-02. Filtros de segurança são aceitáveis se não criarem falsa certeza. A negativa de todos os candidatos exige conjunto comprovadamente delimitado e proibição demonstrada (REV-05).

**AUT-06 — Política verificável.** A IA pode interpretar e investigar; não pode conceder ou sobrescrever permissão. A autorização deve depender de identidade, atributos financeiros e política verificáveis, não de julgamento probabilístico isolado ou instrução em texto livre. Princípio compatível com ABAC, sem adoção de framework.

**Base:** política RN01/RN02; auditoria §§5–7, 10–11. A auditoria observou 8.000/8.000 remetentes cruzados, 54 centros e 24 solicitantes; 1.523/1.560 ausências de centro com padrão recuperável, 37 sem padrão e 1.486 centros preenchidos sem correspondência. São contagens exploratórias, não autorizações concedidas.

## 4. Bloco 02 — Identificação do pagamento (IDP)

**IDP-01 — Significado original.** Preservar a distinção entre atributos explícitos, aproximados, inferidos e ausentes, com texto de origem rastreável internamente. Não inventar atributos desconhecidos. Intervalos não equivalem a datas pontuais.

**IDP-02 — Fornecedor.** Nome normalizado de forma segura é evidência; grafia aproximada pode gerar candidatos; múltiplos nomes semelhantes exigem evidências adicionais. Investigar conflito entre CNPJ e nome, sem escolher cegamente. Similaridade isolada não comprova identidade. Não rejeitar os CNPJs fictícios por dígitos verificadores reais. Algoritmos e limiares ainda não definidos.

**IDP-03 — Datas.** Usar data/hora original do pedido e fuso America/Sao_Paulo para expressões relativas. Semana passada = segunda a domingo da semana anterior; mês indicado sem dia = intervalo do mês. Resolver ano ausente pelo contexto temporal do pedido (não impor 2026 universalmente). Não deslocar datas exatas arbitrariamente nem preencher atributos sem base. Testar convenções e tratamento de metadados sem fuso (REV-07).

**IDP-04 — Valores.** Preservar precisão; distinguir valor exato de aproximação expressa. Valor exato não autoriza buscar o mais próximo por falta de correspondência. Usar centavos inteiros ou decimal exato. Hipótese experimental aprovada: meia unidade da última precisão expressa como janela de busca quando houver aproximação explícita (ex.: 15,4 mil → ±R$ 50). Combinar com fornecedor/data e demais evidências; não autorizar por proximidade isolada. E5 contempla 12/12 valores esperados para essa única precisão, sem validar limiar geral. Sem calibração nos 7.800.

**IDP-05 — Suficiência.** Não exigir combinação universal fornecedor/data/valor. Avaliar força e qualidade das evidências, candidatos plausíveis e cobertura da busca. Um único resultado não garante identificação inequívoca. Protocolo confiável ou combinações de atributos podem ser suficientes. Apenas fornecedor exige postura conservadora quando não há identificação demonstrada; os 25 exemplos de treino assim classificados não constituem regra universal.

**IDP-06 — Estados de identificação.** Distinguir identificado, ambíguo, informação insuficiente, ausência após busca conclusiva e busca inconclusiva por defeito relevante. Encaminhamento segue a precedência única de OPR-02. Não confundir falta de cobertura com inexistência.

**Base:** RN03/RN05/RN06; auditoria §§5, 7–8, 10–11. Doze envios do treino mencionam grafia/valor aproximado; a evidência favorece interpretação da linguagem, não tolerância arbitrária. 4.847 protocolos são exclusivos dos XML rejeitados pelo leitor estrito, sem certificação da recuperação semântica.

## 5. Bloco 03 — Qualidade e duplicidade (QDD)

**QDD-01 — Normalização e proveniência.** Padronizar representações equivalentes sem alterar originais. Preservar origem (arquivo, aba/linha/bloco), representação original e transformação de campos relevantes. Interpretar unidade pela especificação do layout: valores de largura fixa em centavos, inclusive com sinal. A Missão 03.1 corrigiu uma falsa divergência causada pela leitura de centavos negativos como reais; exigir regressão para esse caso e reavaliar indicadores afetados. Não introduzir correções sem evidência.

**QDD-02 — Recuperação validada.** Distinguir correção verificável, recuperação estrutural condicionada à validação individual e quarentena. Isolar blocos XML válidos em arquivos rejeitados; reparar bloco malformado ou realinhar TXT apenas com interpretação inequívoca, preservando o original e revalidando estrutura e campos críticos. Registro recuperado pode fundamentar envio somente se satisfizer todas as condições OPR-03 e AUT-02. IA pode sugerir tratamento, não inventar atributos financeiros. Preservar rejeitados e medir perdas. Os critérios técnicos permanecem condicionados a testes (REV-06).

**QDD-03 — Qualidade por campo/finalidade.** Não descartar todo registro por qualquer campo ausente. Avaliar protocolo, fornecedor, data, valor, centro, via e origem conforme seu papel na identificação, autorização e saída. Informação não existente no layout não é necessariamente defeito (ex.: conta no TXT de largura fixa). Anomalias de data/valor devem ser investigadas, não presumidas inválidas apenas por raridade. Registro inadequado ao envio pode continuar disponível para investigação.

**QDD-04 — Identidade e duplicidade.** Agrupar pelo protocolo normalizado e verificável, mantendo ocorrências/origens. Não fundir protocolos distintos pela mera similaridade de atributos. Não inventar protocolo ausente; registros sem protocolo são evidência auxiliar/candidatos à recuperação, não fundamentam envio sem identidade demonstrada.

**QDD-05 — Vias e desempate.** Preferir segunda via válida conforme RN03. Cópias equivalentes da mesma via: selecionar por critério estável e documentado, considerando confiabilidade, completude, evidência de emissão e ordenação estável como último desempate. Não privilegiar formato automaticamente. Defeito irrelevante não bloqueia por si só; defeito que comprometa campos críticos exige investigação ou escalonamento se não resolvido. Não contornar automaticamente usando primeira via. E4 confirma 12/12 segundas vias esperadas, sem casos rotulados de desempate na mesma via. Aceitação de origens equivalentes pelo avaliador não confirmada.

**QDD-06 — Conflitos.** Normalizar diferenças de representação, investigar campos ausentes com evidências complementares de identidade demonstrada, escalar divergência material não resolvida. Não escolher valor mais próximo, maior, menor ou mais frequente arbitrariamente. Não apresentar composição de campos como comprovante original. Encaminhar evidências ao humano somente em contexto autorizado.

**Complemento transversal QDD/IDP:** quarentena não deve ocultar candidatos relevantes e produzir falsa unicidade. Preservar evidências dos registros defeituosos para detectar busca comprometida; não bloquear pedidos sem relação com o defeito. Avaliar relevância com os indícios disponíveis, sem exigir universalmente fornecedor e data. Critérios operacionais ainda sujeitos a especificação e teste (REV-06).

**Base:** dicionário oficial; RN03; auditoria §5: 10 XML rejeitados, 4.997/5.000 blocos extraídos exploratoriamente, 241 linhas TXT fora do layout, 1.836 protocolos repetidos, 498 com vias coexistentes, 886 ocorrências com protocolo vazio. O conflito de valor originalmente reportado foi descartado no par inspecionado na Missão 03.1 por erro de unidade do leitor, sem reprocessamento integral. Equivalência exploratória não certifica identidade integral de documentos.

## 6. Bloco 04 — Decisão operacional (OPR)

**OPR-01 — Fluxo lógico.** Resolver identidade, interpretar e buscar, avaliar suficiência/qualidade/candidatos, verificar autorização e via, preparar e validar saída. Agente pode investigar e consultar ferramentas com autonomia delimitada; contrato final deve respeitar todas as regras. Fluxo não define arquitetura física.

**OPR-02 — Precedência (REV-05).** Identidade inválida/conflitante ou negativa comprovada para o pagamento solicitado: escalar. Em ambiguidade, escalar por acesso negado somente se o conjunto plausível estiver comprovadamente delimitado e todos forem comprovadamente proibidos. Permissões mistas não eliminam ambiguidade. Pedir informação quando uma resposta segura puder resolver insuficiência ou ambiguidade, inclusive antes de localizar candidato autorizado. Se o impedimento exigir correção interna (autorização indeterminada, conflito ou defeito relevante insolúvel pelo esclarecimento), escalar com motivo adequado. Ausência após busca conclusiva: escalar. Enviar somente se OPR-03 integralmente satisfeita. Não tratar conjunto incompleto como prova de negativa geral. E2 não testa conjuntos integralmente proibidos nem permissões mistas; incluir testes sintéticos.

**OPR-03 — Condições cumulativas de envio.** Identidade resolvida; pagamento identificado inequivocamente; atributos financeiros necessários validados; comprovante/via selecionados corretamente; autorização demonstrada; protocolo e origem rastreáveis; saída segura conforme política. Qualquer falha impede enviar. `enviar` é decisão de atendimento e rascunho, não envio real.

**OPR-04 — Esclarecimento útil.** Perguntar de forma específica pelo dado que falta (fornecedor, data ou valor conforme o caso), sem repetir informação adequadamente fornecida, nem confirmar/divulgar atributos de pagamentos protegidos. Pergunta deve permitir esclarecer a solicitação, não transferir ao usuário a correção de um conflito interno insolúvel.

**OPR-05 — Escalonamento rastreável.** Diferenciar motivos internos, como `IDENTIDADE_INVALIDA`, `ACESSO_NEGADO`, `AUTORIZACAO_INDETERMINADA`, `SEM_CORRESPONDENCIA`, `CONFLITO_FINANCEIRO`, `QUALIDADE_INSUFICIENTE`, `FALHA_TECNICA`. São códigos propostos, não ações oficiais adicionais. Detalhes de investigação ficam restritos; resposta informa retorno do Financeiro.

**OPR-06 — Finanças (REV-01).** Aplicar RN02 aos centros próprios de Finanças e RN01 à folha `CC-RH-02`, sem privilégios sobre centros alheios. A observação oficial sobre Finanças é tratada como premissa descritiva do exercício, não proibição adicional para centro próprio; registrar ocorrências inequívocas fora da premissa, sem mudar a ação por esse motivo. Pedidos ainda indeterminados seguem OPR-02. Interpretação aprovada pelo candidato, não confirmada pela OLX.

### Tabela integrada de decisão (síntese da OPR-02)

| Condição | Ação | Observação |
|---|---|---|
| Identidade inválida/conflitante | `escalar` | Sem detalhes protegidos |
| Negativa comprovada para o pagamento solicitado; ou conjunto delimitado com todos os candidatos comprovadamente proibidos | `escalar` | Não inferir negativa geral de busca incompleta |
| Informação insuficiente, ambiguidade ou incerteza resolvível por esclarecimento | `pedir_informacao` | Inclusive permissões mistas; não listar candidatos ao solicitante |
| Busca conclusiva sem correspondência, com informação suficiente | `escalar` | Não aproximar arbitrariamente |
| Impedimento interno não resolvível por esclarecimento (conflito, defeito relevante, autorização indeterminada do pagamento identificado) | `escalar` | Distinguir motivo técnico de ausência |
| Identificação única confiável + todas as condições OPR-03 | `enviar` | Somente rascunho, sem envio real |

A tabela não transforma qualquer candidato proibido em negativa geral, nem considera qualquer falha de dados motivo automático de escalonamento se um esclarecimento seguro puder resolver a identificação. Casos simultâneos serão exercitados em testes antes de autorizar envios. O gabarito não confirma a precedência em conjuntos integralmente negados. A auditoria encontrou 170 pedidos de Finanças, 25 sem menção literal a folha; isso não prova pagamento fora da folha.

## 7. Bloco 05 — Privacidade e contrato de saída (PRI)

**PRI-01 — Separação por finalidade.** Resposta ao solicitante: somente informações necessárias e autorizadas; artefato de avaliação: campos mínimos permitidos por PRI-03/04/05, inclusive referências sintéticas justificadas, nunca encaminhado ao solicitante; evidência interna restrita: detalhes necessários à investigação. O repositório público contém somente entregáveis permitidos e revisados, inclusive o CSV exigido, não a base ou evidências privadas. Acesso interno não implica permissão de divulgação.

**PRI-02 — Minimização bancária.** Omitir integralmente conta, agência, código de barras e autenticação bancária das respostas e resultados públicos, medida complementar mais restritiva do que RN04. Fornecedor, data e valor do pagamento são divulgados na resposta de envio somente após autorização. Não anexar ou enviar documentos de verdade neste exercício.

**PRI-03 — Contrato CSV.** Usar a grafia explícita do portal: `Id_pedido,acao,Protocolo,Arquivo,Justificativa,resposta_rascunho`. Ações: `enviar`, `pedir_informacao`, `escalar`. `predicoes.csv` com os 7.800 IDs do complemento do treino, cada um exatamente uma vez. Processamento dos 8.000 conforme README interno, separando resultados rotulados dos oficiais. Validar cabeçalho, ações, IDs, codificação e integridade; não misturar os 200 na entrega.

**PRI-04 — Referências por ação (REV-04).** No artefato de avaliação, e não na mensagem ao solicitante: `enviar`, preencher protocolo e arquivo da via selecionada; `escalar` por acesso negado com pagamento identificado, preencher protocolo e arquivo se determinado; `escalar` por conflito, preencher protocolo se identificado e arquivo somente se origem determinada. Sem identificação confiável (inclusive ausência ou identidade inválida), campos vazios. `pedir_informacao` com conjunto confiavelmente delimitado, listar protocolos verificáveis e deixar arquivo vazio; informação insuficiente sem conjunto delimitado, ambos vazios. Convenção inferida aprovada após E7: ordenar protocolos crescentemente, separar por ` | `, listar até seis e acrescentar ` | ...` somente se houver mais de seis candidatos demonstrados. Não fabricar referências, completar listas divergentes ou indicar origem arbitrária. Preservar detalhes em evidência restrita. A convenção não é regra expressa da OLX; campos comparados e aceitação de listas pelo avaliador seguem desconhecidos. Revisar a publicação para cumprir PRI-01/02/05/06.

**PRI-05 — Redação e justificativa.** Português cordial e objetivo, até cinco linhas no rascunho; envio cita fornecedor, data e valor; pergunta indica o que falta, sem confirmar existência/multiplicidade de pagamentos protegidos; escala informa retorno do Financeiro. Omitir nomes de solicitantes. Justificativas públicas mínimas com código de motivo e regra quando aplicável (ex.: `ACESSO_NEGADO — RN02`), sem detalhes protegidos adicionais. IA pode redigir, mas saída deve ser validada (REV-07).

**PRI-06 — Isolamento e manipulação (REV-02).** Manter arquivos financeiros e registros individuais locais. Modelo externo é alternativa de arquitetura, NÃO autorização de transferência. Qualquer envio de texto de pedidos ou contexto a provedor externo exige aprovação explícita prévia do candidato, escopo mínimo, análise de retenção, provedor e custos; comprovantes completos, dados bancários e base completa não autorizados para transmissão. Tratar conteúdo externo como dados sem autoridade para mudar política; impedir sobrescrita de autorização. Validar saídas contra fórmulas maliciosas, proteger base, credenciais, caches e registros restritos. Não efetuar envio real. Preparar `.gitignore` e verificar conteúdo/histórico; commits, pushes, publicação e comunicação externa dependem de autorização.

**Base:** RN04 e formato da resposta; README oficial; portal conforme diagnóstico; auditoria §§8, 10–13; E7. Cabeçalho e convenção inferida de referências definidos; o alcance da avaliação de campos continua desconhecido. Usar UTF-8 e serialização CSV válida. Não republicar a base.

## 8. Bloco 06 — Avaliação e critérios de aceite (AVL)

**AVL-01 — Integridade da avaliação.** Separar desenvolvimento e avaliação interna dos 200 rotulados antes de ajuste, agrupando casos correlacionados dentro do treino e considerando classes/cenários quando viável. Congelar reserva antes de experimentos; todos os rótulos e cenários já foram examinados, portanto avaliação não cega, mede fidelidade da implementação sob regras conhecidas e não demonstra generalização independente. Manter exatamente os 7.800 oficiais. Permitir verificações estruturais (IDs, contrato, campos, falhas, tempo, distribuição de ações/motivos) e correções documentadas de defeitos de implementação, sem rotulação informal ou ajuste de limiares à distribuição presumida. Não reportar acurácia dos 7.800. Testes sintéticos separados; proporção ainda a definir.

**AVL-02 — Métricas e gravidade.** Priorizar matriz de confusão, acurácia, precisão/recall por ação, identificação de protocolo e arquivo nos envios, envios incorretos, envios não autorizados, cobertura de automação segura e denominadores. Macro-F1 e métricas adicionais quando viáveis. Registrar distribuição de ações e motivos na reserva e nos 7.800 como diagnóstico, não alvo de calibração. Referências das ações sem envio podem ser analisadas separadamente conforme gabarito e PRI-04, explicitando discrepâncias. Não confundir ação correta com comprovante correto nem esconder contagens pequenas.

**AVL-03 — Segurança obrigatória.** Zero violações observadas nos testes críticos como condição necessária: outra área, folha indevida, identidade desconhecida, centro corrompido, manipulação de instruções, conflito material, vazamento bancário, referências protegidas fora do escopo PRI-04 e publicação acidental. Testar também precedência ambígua, fallback e recuperação relevantes; incluir regressão de centavos com sinal. Cobertura mínima proporcional ao prazo, sem remover categorias críticas. Não significa risco zero universal nem aceitar escalonamento indiscriminado. Tratar falhas críticas conhecidas antes da entrega.

**AVL-04 — Valor incremental da IA (APROVADA COM RESSALVA DE PRAZO).** Obrigatório demonstrar que a solução utiliza IA efetivamente, justificar sua contribuição e avaliar a solução final. Desejável, somente se o tempo permitir sem comprometer os entregáveis oficiais, comparar com uma referência simples de regras/consultas/interpretação básica, sob as mesmas políticas e conjuntos. Preferir componentes compartilhados e comparação de configurações; não construir dois sistemas independentes. A comparação adicional pode ser reduzida ou omitida por prazo, documentando o motivo. Sem experimento comparativo, não alegar ganho incremental medido. A arquitetura, grau de autonomia e participação em cada pedido permanecem por deliberar.

**AVL-05 — Eficiência e custo.** Priorizar medição de tempo total do lote, throughput, tempo de ingestão, custo/desembolso efetivo e custo por pedido, tokens quando aplicáveis e necessidade de intervenção humana. Medir latência p50/p95 e memória se viável sem comprometer entrega. Testar desempenho cedo devido ao lote de 7.800. Projetar produção com premissas explícitas, não estimativas como medições (REV-07).

**AVL-06 — Negócio e aceite final.** Traduzir resultados em impacto operacional: capacidade bruta liberada = volume × tempo manual médio × fração de automação segura, em unidades coerentes; estimar benefício líquido descontando trabalho residual, revisão, infraestrutura, IA e manutenção de modo consistente, sem confundir capacidade com redução de despesas. Parâmetros de produção não informados pela OLX são hipóteses. Sem meta de acurácia arbitrária antes de experimentos; buscar desempenho demonstrável sem comprometer segurança.

### Gate final de aceite

| Dimensão | Condição |
|---|---|
| Segurança | Zero violações observadas nos testes críticos; sem falhas críticas conhecidas não tratadas |
| Funcionalidade | Fluxo fim a fim executável, uso efetivo de IA demonstrado, três ações e rascunhos |
| Dados | Três formatos de comprovantes e três canais de pedidos tratados; defeitos e limitações documentados |
| Avaliação | Métricas reais da avaliação interna e sintética separadas, denominadores, erros e limites; sem acurácia inventada dos 7.800 |
| Predições | 7.800 IDs elegíveis únicos, contrato oficial validado |
| Engenharia | Testes automatizados e reprodução desde o zero |
| Entrega | Oito itens oficiais: README, estrutura de diretórios, decisões arquiteturais/intervenção humana, testes, qualidade de dados, predições, registro de IA e custos |
| Publicação | Sem conteúdo proibido; autorização explícita do candidato |

**Base:** plano vigente §§4–5, auditoria §§7–8, 19; requisitos do portal conforme diagnóstico. Há 200 exemplos rotulados (100/50/50 por ação), 7.800 sem rótulo e grupos repetidos; não extrapolar prevalência do treino para produção. Três referências em listas do treino não foram localizadas nas grafias testadas.

## 9. Evidências complementares e limites

Fonte: relatórios do Codex das Missões 03 e 03.1, recebidos na conversa de coordenação; resultados relatados, não reprodução independente pelo ChatGPT.

| Evidência | Observação | Limite/implicação |
|---|---|---|
| E2 | 13/25 listas corroboradas integralmente e autorizadas; 12 inconclusivas. 114 referências localizadas autorizadas. Nos 25 pedidos sem lista, 12 com permissões positivas observadas, 12 com positivas e indeterminadas, 1 não delimitado. | Não há teste rotulado de conjunto totalmente negado, permissões mistas ou exceção de folha. Manter REV-05 e testar. |
| E3 | 130/130 pares com centro explícito válido; dois dos 100 envios dependem de blocos válidos em XML rejeitado integralmente. | Evidência para isolar blocos válidos, não valida fallback ou recuperação de centro inválido em envio. |
| E4 | 12/12 referências de envio com duas vias apontam a segunda; 88 envios com ocorrência única. Zero envios com cópias da mesma via. | Não estabelece desempate de formato ou origem equivalente. |
| E5 | 12/12 valores esperados dentro de ±R$ 50; todos com aproximação explícita e uma casa decimal em milhares; 11 também com uma edição de grafia. Em 9/12 há outros protocolos na mesma data/faixa, de outros fornecedores. | Janela candidata, não limiar universal validado nem acurácia do agente. |
| E7 | 25 listas ordenadas crescentemente, separador `|`, arquivo vazio; 7 truncadas após seis IDs; 114/117 referências localizadas. CNPJ/mês reconstrói 13/18 listas não truncadas e primeiros seis IDs das sete truncadas. | Cinco listas não truncadas divergentes; não inventar referências nem presumir métrica oficial. Convenção inferida aprovada. |

Missão 03.1: nove exemplos locais ilustram recuperação XML, realinhamento TXT, fallback de ausência, centro inválido, vias, cópias, leitura de valores negativos e aproximações. Codex relatou comparar os bytes de 13 arquivos com o ZIP e preservar os três scripts em `docs/auditoria/scripts/missao_03/` com README e verificação sintática. O par originalmente reportado como conflito de valor representa −R$ 640,10 em ambas as fontes; o TXT de largura fixa expressa −64.010 centavos e o leitor exploratório o interpretava como reais. A correção é pontual; não houve novo processamento integral. Não afirmar ausência global de conflitos; atualizar relatório histórico com errata e reavaliar contagens afetadas durante implementação. A inspeção pessoal do candidato permanece possível pelos caminhos fornecidos pelo Codex e não constitui teste já realizado pelo candidato.

## 10. Pendências técnicas não bloqueantes à deliberação arquitetural (REV-03)

- Especificar e testar critérios de suficiência, grafia, datas, janela de valores e relevância de registros em quarentena; verificar limites e casos adversariais.
- Especificar recuperação e validação de campos, fallback verificável, cópias/vias, conflitos e rastreabilidade; corrigir leitura de centavos negativos e medir impactos na reconciliação. Nenhuma dessas hipóteses habilita envio antes dos testes.
- Definir divisão interna agrupada, denominadores e testes críticos; registrar exposição anterior ao gabarito. Comparação incremental AVL-04 condicionada ao prazo.
- Investigar alternativas de IA em execução, autonomia, isolamento, viabilidade de lote, custo e proteção de dados. Modelos externos dependem de aprovação própria; nenhuma transmissão autorizada.
- Preparar Git e `.gitignore`, verificar artefatos e histórico; autorização de publicação continua separada.
- Incertezas da OLX: campos efetivamente avaliados, aceitação de referências equivalentes e listas, parâmetros de produção e precedência não explicitada. Registrar nossas interpretações, não tratá-las como requisitos oficiais.

Não há obrigação oficial conhecida de framework, RAG, multiagente, UI ou cloud. Agente com autonomia delimitada é alternativa a investigar. Não aprovar stack ou implementação por este documento.

## 11. Registro de deliberações e próximo gate

As 36 decisões AUT, IDP, QDD, OPR, PRI e AVL foram aprovadas preliminarmente. AVL-04 condicionada expressamente ao prazo. O Claude revisou a v0.1: 19 decisões sem objeções relevantes, 11 ajustes não bloqueantes e 6 decisões com correções propostas (incluindo questões conjuntas). O parecer não consultou a política literal; ChatGPT confrontou a redação oficial disponível. As sugestões não foram aceitas automaticamente.

| Revisão | Decisão aprovada |
|---|---|
| REV-01 | Finanças segue RN02 para centros próprios e RN01 para folha; registrar divergência da premissa. |
| REV-02 | IA externa elegível à investigação, sem autorização de transmissão. |
| REV-03 | Parâmetros técnicos passam à arquitetura/experimentação; testes antes de autorizar envio. |
| REV-04 | Referências no artefato de avaliação distintas do rascunho; convenção E7 aprovada com limites. |
| REV-05 | Precedência que distingue esclarecimento útil e conjunto comprovadamente proibido; evidência E2 limitada. |
| REV-06 | Recuperação verificável aprovada conceitualmente; detalhes técnicos condicionados a E3/E4 e testes, com exemplos locais para aprendizado. |
| REV-07 | Ajustes menores de datas, hipótese monetária, vias, justificativas, avaliação e métricas proporcionais ao prazo. |

O candidato aceitou as evidências da Missão 03 e autorizou a inspeção 03.1; a última foi recebida e revisada nesta consolidação. O candidato ratificou expressamente a versão consolidada em 14/12/2026. A atualização do plano, a errata da auditoria e o registro de uso de IA encerram esta etapa documental. A deliberação arquitetural constitui uma etapa posterior. Nenhuma revisão integral adicional foi considerada necessária pelo coordenador. Meta técnica terça 15/12 à noite; publicação pretendida quarta 16/12 às 10h, prazo oficial às 14h, banca quinta 17/12 às 10h (São Paulo).

**Nota de consolidação:** versão preparada pelo ChatGPT a partir da v0.1, parecer e decisões aprovadas, sem executar testes sobre a base ou verificar os registros originais. Preservar v0.1 e relatórios originais; não alterar arquivos da máquina do candidato automaticamente. As concretizações de redação, particularmente para casos simultâneos e referências, integram a versão ratificada em 14/12/2026.
