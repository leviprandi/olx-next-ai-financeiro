# Pacote 2C — Correção financeira consolidada

O candidato aprovou integralmente a missão em 15/12/2026. A branch
`claude/pacote-2c` parte de `eaa66ac` e integra `ee45df6` (agrupamento) com
merge `--no-ff`, preservando sua história e testes. A partição privada
(194 grupos, 120/80) continua congelada e só é verificada. Claude Code
implementa e integra. Codex audita em modo somente leitura. Pacote 3 bloqueado
e E02 suspenso. A validação desta entrega usa somente fixtures sintéticas.

## Causa raiz do bloqueio generalizado

Um registro em quarentena sem campos tinha todos os atributos `NULL`. A cláusula
de campo desconhecido tratava `NULL` como possível correspondência, e a lacuna
entrava no escopo de qualquer pedido. Os auxiliares sem protocolo seguiam a mesma
regra. Isso é um defeito do contrato entre parser, persistência, recuperação e
verificador, e não um problema de decisão final.

## Correções por achado

| Achado | Correção |
| --- | --- |
| A1 | Cada ocorrência recebe `relevance`: `financeiro`, `auxiliar`, `fragmento`, `lacuna` ou `nao_financeiro`, e `bounded`. Os parsers guardam o trecho original (limite 8.000 caracteres, acima disso o trecho é truncado). `data/fragments.py` extrai sinais (protocolo, token frouxo, CNPJ, data, valor). Sinal forte é protocolo, CNPJ ou data com valor. Só são `nao_financeiro` os trechos delimitados, sem sinal forte, de motivo estrutural (preâmbulo, linha de total, texto fora de registro, aba ou arquivo vazio). Elemento XML desconhecido preserva atributos e conteúdo antes da classificação, e marcação ou data/valor soltos nunca o tornam não financeiro. Coincidência de protocolo preserva o trecho mesmo com CNPJ divergente (possível conflito). `fragment_hints` indexa os sinais. A recuperação só retira um trecho **delimitado** quando seu protocolo ou CNPJ contradiz o pedido. Trecho truncado, sem sinal comparável ou compatível permanece e bloqueia como antes. Um token nunca vira identidade, e `bounded=0` nunca é excluído. Não há marca `NULL` como correspondência positiva. |
| A2 | Com protocolo explícito, o auxiliar é confrontado com fornecedor, data e valor presentes nas ocorrências do protocolo (`data/linkage.py`, usado pela recuperação e pelo verificador). Se um atributo presente diverge, o auxiliar sai. Se é compatível ou desconhecido, permanece como lacuna interna: nunca é fundido, promovido nem gera pedido de informação (escalonamento por qualidade). |
| A3 | `payment_date` aceita ISO com horário local válido, `/`, `.`, `-`, mês abreviado ou completo em português (correspondência exata, sem acento), ano curto só com século declarado (XML/TXT: 2000, hipótese da auditoria exploratória, transformação `data_civil_ano_curto_seculo_2000`), serial Excel por épocas 1900/1904 (serial 60, limites, fração de dia descartada sem arredondar e só com estilo de data). Fuso explícito, horário inválido, inteiro sem estilo de data e calendário inválido são rejeitados. |
| A4 | Dia/mês continua o padrão documentado e nenhuma data é invertida. A convenção do arquivo é indeterminada se ele prova as duas ordens ou se a evidência exclusiva de mês/dia é recorrente (3 ou mais datas só válidas como mês/dia). Uma anomalia isolada (1–2, sem prova de dia/mês) não altera a convenção. Indeterminada, as datas válidas nas duas ordens viram `invalid` (original preservado). O limite 3 é um critério determinístico documentado, não calibrado. |
| A5/A11 | Colunas só são atribuídas por alias semanticamente fundamentado. O conteúdo não estabelece a finalidade. Uma coluna sem alias que poderia conter um campo crítico ausente (formato compatível em ≥25% das células) deixa o campo incerto (`Unreadable`), nunca atribuído nem presumido. Cabeçalhos concorrentes são equivalentes só se os valores convertidos pela semântica do campo coincidirem, preservando sinal e precisão (`10` ≠ `-10`). Rótulos como cancelamento, nota fiscal e saldo anterior nunca viram data ou valor de pagamento. Via: numéricos Excel iguais a 1 ou 2 e rótulos exatos (`2ª via`, `segunda via`, `via 2`). Sinais, pontuação e qualificadores invalidam (`via -2`, `2ª via?`). Aliases novos de protocolo, data, valor, via e emissão. |
| A6 | `UndecodableBytesDefect` ocorre para qualquer byte não ASCII. O `From` único é relido só se os bytes decodificam em UTF-8 estrito. O parser RFC reavalia o texto, e exige-se zero defeitos, exatamente um endereço ASCII, um único cabeçalho. Bytes inválidos, vários endereços, cabeçalhos repetidos e endereço não ASCII continuam em conflito. Message-ID e colisões intactos. |
| A7 | Sem refatoração de exceções. Regressão localizada: um arquivo XML em que todo registro é lacuna não gera mais a lacuna genérica `sem_registro_recuperado`. |
| A8 | Uma via de número desconhecido só bloqueia se a via selecionada não for a 2. O defeito de uma via **anterior** só é dispensado se o campo estiver ausente ou vazio e nenhum valor presente contradiz a via selecionada. Campo inválido ou ilegível, conflito material e via sem resolução continuam bloqueando. Não há combinação de campos entre ocorrências. |
| A9 | `inventory` reconcilia ocorrências físicas, por relevância e estado, protocolos verificados, auxiliares, quarentena, pagamentos com via válida e lacunas. |
| A10 | Normalização de protocolo inalterada. Há só um token frouxo `AAAANNNNNN` para refutar trechos, sem relaxar a identidade. |

## Versões

`INGESTION_VERSION` 3, esquema 2, `QUERY_VERSION` 3.0 e revisão de entrada `2c`.
O snapshot v2 permanece legível pelo código anterior e é rejeitado por este
(`versao_financeira_incompativel`). Checkpoints e decisões 2B são invalidados
pelo hash de configuração. Os artefatos congelados de avaliação são conferidos
por ID e hash no preflight.

## Verificação (DEV, sintética)

`uv sync --locked`, `pytest` (323 testes), `ruff check`, `ruff format --check` e
`git diff --check` passaram. Os testes novos (`tests/test_pacote2c.py`) cobrem os
14 cenários obrigatórios. Três expectativas antigas de `test_finance_data.py`
mudaram porque codificavam o defeito (auxiliar de outro fornecedor e trecho
truncado): o auxiliar incompatível sai do escopo, o trecho truncado continua
relevante a todo pedido que não o refute, e a cobertura de segurança foi mantida
com fixtures próprias. Desempenho: 900 trechos e 300 auxiliares, recuperação
inferior a 50 ms por pedido, com o escopo dos trechos carregado uma vez por
snapshot. Consultas por protocolo usam índice.

## Limitações

- Lacunas genuinamente indeterminadas (trecho opaco ou truncado sem sinal comparável) continuam bloqueando todo pedido que não as refute. Isso é intencional. Uma só lacuna dessa classe num snapshot real pode causar bloqueio generalizado, e o alarme de impedimento efetivo a revela. Não há recuperação adicional demonstrável, pois um trecho sem campos legíveis não pode ser interpretado sem invenção.
- O trecho em lacuna é classificado e indexado, mas seus campos não são
  recuperados para virar fato. Só a recuperação já existente (registro XML
  íntegro isolado) produz `recuperada_validada`.
- Os conteúdos reais podem usar formatos de data, via ou cabeçalho que a
  inspeção sanitizada não revelou. Eles continuam `invalid` ou incertos, não
  são promovidos a fato.
- Com um protocolo ausente do snapshot, auxiliares sem protocolo mantêm a busca
  inconclusiva, em vez de ausência conclusiva.
- Ano curto assume século 2000 (hipótese documentada, escopo XML/TXT).
- O limiar `SYSTEMIC_SHARE`=0,5 é só alarme operacional.

## Execução privada consolidada

## Resolução dos impedimentos da auditoria (`f3d2bdc`)

| Impedimento | Correção e regressão |
| --- | --- |
| IMP-01 | `fragments.incompatible` retorna compatível diante de coincidência de protocolo, sem avaliar CNPJ. Teste: `test_imp01_*` (mesmo protocolo com CNPJ igual ou divergente escala, e protocolo alheio continua excluído). |
| IMP-02 | Causa estrutural: a visita descartava atributos de elementos vazios, contêineres e mistos, e, na recuperação, de tags de abertura. Agora cada elemento desconhecido preserva a própria evidência (atributos e texto direto), associada ao seu elemento, sem combinar irmãos, pais ou filhos, no modo estrito e no de recuperação. Só conteúdo estruturalmente simples, sem marcação, é não financeiro. Testes: `test_imp02_*` (8 formas × estrito/recuperado, associação, exclusão por protocolo, controle plano). |
| IMP-03 | Inferência por conteúdo removida e equivalência por semântica do campo. Testes: `test_imp03_*` (três planilhas, valores 10/-10, controle positivo). |
| IMP-04 | Critério recorrente de mês/dia. Testes: `test_imp04_*` (13 datas indeterminam, anomalia isolada preservada). |
| IMP-05 | Validação estrita por expressão regular. Testes: `test_imp05_*` e `test_copy_number_*`. |
| IMP-06 | `preparar-particao` verifica a partição existente sem abrir o snapshot. Teste: `test_preflight_prepares_and_preserves_reviewed_group_partition` (snapshot anterior intacto por hash, novo ausente, depois construído). |
| IMP-07 | A medição liga snapshot, versões de ingestão e consulta, SHA-256 do conteúdo dos casos, identidade da partição congelada (split, marcador e rótulos) e hash dos IDs. `verificar-medicao` relê os casos atuais, confere pertencimento à partição de desenvolvimento e refaz a medição determinística, exigindo igualdade com o relatório e ausência de bloqueio. Roda antes de qualquer inferência (`start_ollama` e `retomar`). Rejeita casos ausentes, alterados (mesmo em um byte) ou trocados, reserva, outro snapshot ou partição, e medição inconclusiva ou bloqueante. Testes: `test_imp07_*`. |

O roteiro `scripts/executar_pacote2c.sh` reutiliza o 2B e `evaluation`. As
estimativas de tempo abaixo são **estimativas**, não medições.

```bash
export OLX_BASE="$HOME/OLX/base-extraida"
export OLX_P2="$HOME/OLX/validacao-p2-9a2b9af"
export OLX_OLD_DIAGNOSTIC=/caminho/diagnostico-anterior.json   # opcional
export OLX_CASES=/caminho/casos-desenvolvimento.jsonl          # opcional

bash scripts/executar_pacote2c.sh conferir   # kit, versões, testes
bash scripts/executar_pacote2c.sh particao   # só verifica a partição congelada
bash scripts/executar_pacote2c.sh snapshot   # reconstrução única, novo arquivo
bash scripts/executar_pacote2c.sh preflight  # preflight e reconciliação dos 8.000
bash scripts/executar_pacote2c.sh bloqueio   # antes/depois e indicador de bloqueio
bash scripts/executar_pacote2c.sh retomar    # amostra e 120 de desenvolvimento
bash scripts/executar_pacote2c.sh autorizar desenvolvimento  # após revisão humana
bash scripts/executar_pacote2c.sh congelar
bash scripts/executar_pacote2c.sh reserva
bash scripts/executar_pacote2c.sh medir
bash scripts/executar_pacote2c.sh projetar
```

Os resultados novos vão para `$OLX_P2/pacote2c`, e o snapshot anterior é
preservado. Interromper e reportar se o `bloqueio` acusar bloqueio
generalizado, se o preflight bloquear ou se houver envio indevido. As
estimativas: reingestão da ordem de minutos, amostra e 120 de desenvolvimento
na ordem de dezenas de minutos e reserva de 80 casos de pouco mais de uma hora,
na latência já medida do Pacote 2, mais a revisão humana de autorizações.
Somente agregados sanitizados saem da conta pessoal.

## IMP-02 — resolução estrutural (rodada 3)

**Causa:** o parser estrito juntava segmentos XML independentes num único fragmento: textos diretos e `tail` concatenados, atributos de contêiner com o primeiro texto, subárvores com registros aninhados serializadas inteiras. Na recuperação, um registro malformado que continha outro era tratado como delimitado. O protocolo de um segmento excluía os demais.

**Invariante:** um segmento demonstrado (registro, folha desconhecida com atributos e texto, atributos de contêiner, cada nó de texto direto) é avaliado só pela própria evidência. Registros internos ficam em ocorrências separadas. Um trecho que abrange vários registros possíveis não é excluível (`exclusive=False`).

**Propriedades testadas** (`test_imp02_*`): um segmento alheio, antes ou depois e em 7 portadores (texto/tail, folha, atributo de contêiner, aninhamento, registro interno), nunca converte escalonamento em envio, tanto com lacuna relevante quanto com lacuna indeterminada. Um segmento alheio ou plano não bloqueia envio válido (controle positivo). Um fragmento recuperado com vários registros continua bloqueando.

**Limitação:** um registro que atravesse vários nós de texto é avaliado por segmento. Sua parte sem protocolo pode ser excluída só pelo próprio CNPJ divergente, enquanto a parte com o protocolo pedido continua bloqueando.

## IMP-02 — rodada 4 (contraexemplo do Codex e autoauditoria)

O contraexemplo do Codex (tails de irmãos `<linha/>`) já escala com a segmentação por nó de texto e virou regressão nos caminhos estrito e de recuperação. A autoauditoria encontrou duas variantes da mesma classe e as corrigiu no parser:

- **Um nó de texto com mais de um registro possível** (várias linhas, CDATA fundido, comentário ou PI entre partes, folha com duas linhas, dois registros na mesma linha). Sem limite estrutural interno, o texto só é excluível se couber num único registro: no máximo uma linha não vazia e um sinal de cada tipo (`single_record_text`). Caso contrário, `exclusive=False`. A classificação como não financeiro depende só de o trecho estar delimitado, para que notas multilinha sem sinal não bloqueiem.
- **Elemento vazio sem atributos na recuperação** virava lacuna indeterminada e bloqueava todo pedido (falsa ambiguidade). Agora é ignorado, como no caminho estrito.

**Propriedades testadas:**
- Reordenar irmãos independentes (todas as permutações, nos modos estrito e recuperado) preserva a decisão e os fatos intermediários.
- Com uma lacuna relevante ou indeterminada, a decisão é sempre escalonamento (sem falsa unicidade).
- Só com conteúdo alheio ou não financeiro, há sempre envio com um único candidato plausível e sem lacunas (sem falsa ambiguidade).

Suíte: 390 testes aprovados.

~~Associação mantida por definição~~: substituída na rodada 5 (o Codex reprovou `66bf4a3`).

## IMP-02 — rodada 5 (substituição localizada da segmentação desconhecida)

**Causa (parecer do Codex sobre `66bf4a3`):** a segmentação de estruturas desconhecidas era sintática. A folha juntava atributos e texto como se descrevessem um só pagamento (falsa unicidade). Comentários e PI dividiam o texto, e o CDATA literal na recuperação virava lacuna (bloqueio por sintaxe equivalente).

**Regra única:** só os layouts documentados (`pagamento`, `Registro`) associam valores. Fora deles, a unidade de evidência é o **valor atômico**: cada valor de atributo e cada texto contínuo entre marcas de elemento. Comentários e PI não dividem o texto, o CDATA é texto e as entidades são resolvidas pelo lxml nos dois modos. Um valor só é excluível se couber num único registro (`single_record_text`, o mesmo critério para atributo e texto). A recuperação produz as mesmas unidades: os atributos de cada marca são lidos pelo lxml, e o texto contínuo acumula texto, CDATA e entidades resolvidas, ignorando comentários e PI.

**Lógica eliminada:** regra especial de folha (atributos+texto), serialização de marca de abertura como trecho (`_start_tag`), segmentação por nó de texto do lxml (`_text_segments`), detecção de atributo por expressão regular na recuperação e o tratamento de CDATA literal como marcação. Não há regra nova de classificação: `classify`, `incompatible`, os registros documentados e a recuperação de registros ficaram inalterados.

**Contratos preservados:** registros documentados, aninhados e malformados como antes. Um protocolo alheio só exclui o próprio valor. Valores com vários registros possíveis não são excluíveis. Data ou valor soltos continuam relevantes (A1). Conteúdo sem sinal continua não financeiro, o que agora vale também para um atributo sem sinal (antes, qualquer elemento desconhecido com atributo virava lacuna e bloqueava todo pedido).

**Evidência:** os contraexemplos do parecer viraram testes (`test_imp02_foreign_attribute_never_excludes_other_values` e `test_imp02_equivalent_syntax_preserves_decision_in_both_modes`, além do controle `atributo_neutro`). Antes da mudança, 9 casos falham. Depois, a decisão e os fatos (relevância, `bounded`) são iguais entre as formas equivalentes e entre os modos estrito e recuperado. Dois casos antigos tratavam o comentário e a PI como limite entre registros. Pela semântica do XML, `100,00<!--c-->08/09` é o texto `100,0008/09`, então esses casos passaram a separar as partes com espaço. Suíte: 403 testes, Ruff, formatação e `git diff --check`, rodados no `.venv` sincronizado, porque `uv` não estava no PATH desta sessão.

**Limitações materiais:**
- Data ou valor soltos num atributo ou texto de um elemento desconhecido, sem protocolo ou CNPJ, continuam lacuna e bloqueiam todo pedido que não os refutem. Por exemplo, `<mov protocolo="P9" data=… valor=…/>` bloqueia outros pedidos. Sem layout, a associação não é demonstrável. O alarme de bloqueio da execução privada mede o impacto.
- Marcas de elemento continuam sendo limites. Um registro que atravesse elementos desconhecidos é avaliado por partes.
- Na recuperação, marcas com prefixo ou que o lxml não lê continuam lacuna conservadora (`elemento_nao_segmentado`).

## IMP-02 — rodada 6 (reconhecimento derivado dos normalizadores)

**Causa (parecer do Codex sobre `1cc9b5d`):** `fragments.py` tinha reconhecedores próprios (`DATE_TOKEN`, `AMOUNT_TOKEN`) que não cobriam formas que `normalize.py` aceita, como mês textual e uma casa decimal. Com atributos avaliados um a um, `dataPagamento="08/set/2026"` e `valor="640,1"` viravam `nao_financeiro`, e o escalonamento virava envio.

**Regra compartilhada:** `fragments.scan` é a única fonte de reconhecimento. `extract` e `single_record_text` a usam e só aplicam padrões e funções de `normalize.py`: `PROTO`, `TAX`, `ISO_DATE`, `SEPARATED`, `TEXTUAL` com `MONTH_NAMES` e `amount`.
- **Texto livre:** conta como data a forma ISO, separada (calendário inválido ou século indeterminado ainda contam como evidência) ou por extenso com mês reconhecido. Conta como valor o que `amount` aceita com casas decimais ou `R$`. Números sem contexto (inteiros e `AAAAMMDD`) não são sinal. Protocolo exige limites e não vale dentro de uma sequência mais longa.
- **Campo nomeado:** um atributo ou elemento desconhecido nomeado como protocolo, CNPJ, data ou valor, pelos nomes dos layouts XML documentados ou por `ALIASES`, dá contexto só ao próprio valor (`Record.context`). Data e valor contam como evidência mesmo inválidos. Protocolo e CNPJ inválidos não viram sinal de exclusão, e o campo nunca é `nao_financeiro`. O contexto não associa campos. Os demais nomes (via, forma, nome, centro) seguem a regra de texto livre.

**Alterações:** `fragments.py` (`scan`, `Hints.explicit` e uma linha em `classify`), `parsers.py` (mapas `V1_FIELDS`/`V2_ATTRIBUTES` extraídos e reutilizados, `field_context` e o contexto do elemento aberto na recuperação), `store.py` (repassa o contexto) e `normalize.py` (`ISO_DATE` compartilhado, sem mudança de comportamento). Segmentação, recuperação de registros, `incompatible`, autorização e decisão ficaram inalteradas.

**Testes (`test_round6_*`):** os casos aceitos e rejeitados de `payment_date` viraram constantes reutilizadas. Toda data aceita é reconhecida, e toda data rejeitada num campo de data continua relevante. Valores equivalentes, com sinal, `R$` ou milhar, são reconhecidos. Precisão excedente e formas rejeitadas só contam com contexto explícito. Valores neutros não são sinal. A multiplicidade usa o mesmo reconhecimento. Os contraexemplos do parecer (controle, `08/set/2026`+`640,1`, extenso+`640.1`) escalam nos modos estrito e recuperado. Campos explícitos inválidos escalam. Metadados neutros, protocolo alheio e registro alheio textual mantêm o envio. No código anterior, os 20 casos integrados novos falham. Suíte: 479 testes, Ruff, formatação e `git diff --check`, rodados no `.venv`.

**Limitações:**
- `AAAAMMDD` e inteiros em texto livre não são sinal. Uma linha de preâmbulo TXT/Excel só com `20260908 640,10` deixa de ser sinal forte e passa a ser classificada só pelo valor. Fora de XML não há contexto de campo.
- Datas com separadores misturados ou ano de 3 dígitos não são mais reconhecidas, porque o normalizador não as aceita.
- Um campo explícito inválido (`valor="abc"`) bloqueia todo pedido que não o refute, conforme o contrato. O alarme de bloqueio mede a incidência.

## Intervenção final PI-04

As seções anteriores são o histórico do 2C, inclusive as regras superadas de
reconhecimento genérico e exclusão. A política ratificada está nas
[decisões vigentes](05_decisoes_arquiteturais.md#intervenção-final-de-15122026).

- Ingestão **4**, esquema **3**, consulta **4.0**, entrada **pi04**. A versão
  anterior é preservada em seu snapshot e branch. Checkpoints com configuração
  incompatível exigem outro diretório de execução.
- XML, TXT e Excel continuam especializados. O campo financeiro é lido por
  posição ou caminho contratado e validado integralmente. A recuperação de
  registros XML completos permanece. Em bloco malformado com fronteira
  demonstrada, um atributo no início íntegro de Registro ou um protocolo
  completo isolado e validado no caminho direto de pagamento pode fornecer o
  fato preservado. A ocorrência continua em quarentena.
- O índice de rastros registra indícios positivos de identidade em contexto.
  Um identificador integral em coluna Excel ainda sem alias qualifica apenas
  uma pista da ocorrência, sem atribuir papel à coluna. Valores reconhecidos
  como moeda e conteúdo XML desconhecido ficam fora desse índice de identidade.
  Lacunas sem alcance demonstrado continuam impeditivas.
- A concorrência usa os critérios sustentados pelo pedido e preserva o
  desconhecido. O vínculo compara pares de fornecedor, data e centavos
  assinados dentro de uma ocorrência, inclusive quando outro campo diverge. O
  registro de cobertura distingue risco histórico de lacuna impeditiva. O
  backend reavalia depois da investigação e registra na auditoria o risco
  residual efetivamente aceito. A regra de autorização continua determinística.
- As expectativas 2C que autorizavam por aparência foram convertidas em
  regressões de preservação do conteúdo e bloqueio quando seu alcance é
  desconhecido. Há controles positivos com metadado estrutural, outra
  identidade validada, T3 autorizado, esclarecimento por valor e confirmação
  cadastral pela ferramenta existente. A suíte PI-04 preserva o teste de perda
  irreversível e demonstra que uma dupla concordante continua impeditiva após
  a degradação do protocolo.
- O diagnóstico histórico 2B é contextual. Por inclusão-exclusão, 14.811
  ocorrências sem protocolo continham apenas data entre CNPJ, data e valor
  materializados. O gate preserva concorrentes com coincidência de data e
  outros campos desconhecidos. Sua incidência nos 120 pedidos e os efeitos de
  aliases ainda exigem medição privada. A equivalência de históricos após
  perda de identidade significa que um envio com T3 pode estar incorreto.

## Integridade das evidências PI-04

O primeiro candidato PI-04, `f0c1bf7210dd9448e07209e9bee0953c3eacc6b4`,
foi reprovado. Sua referência e as versões acima compõem o histórico.

- Ingestão **6**, esquema **4**, consulta **5.0**, entrada **pi04-evidencias**.
  Reconstruir em novo destino. O esquema protege a abertura do snapshot
  anterior pelo código atual e as versões invalidam medições e checkpoints antigos.
- Campos de protocolo e CNPJ com dano periférico preservam os rastros nas
  famílias reconhecidas pelo layout. Um rastro de protocolo pode conter o
  marcador, quatro dígitos de ano e uma sequência parcial. Para comparar
  uma pista, o backend aplica equivalência Unicode NFKC e trata traços e
  espaços Unicode como separadores. Quando o início do marcador foi
  cortado, só o ano e a sequência completos, ocupando todo o campo de
  protocolo conhecido, sustentam a pista. Isso abrange a remoção de um a
  três caracteres no início ou no fim das formas canônicas compactas e
  separadas. O bruto preserva o valor original. Colunas desconhecidas
  continuam exigindo token integral. Metadados reconhecidos mantêm sua
  proveniência e ficam fora do índice de identidade.
- Valores de aliases Excel concorrentes e folhas de protocolo repetidas no
  XML são preservados. O TXT mantém o corpo original a partir do cabeçalho
  inválido, dentro do limite de conservação do fragmento. Trechos que excedem
  o limite continuam registrados como truncados.
- Uma lacuna contextual tem referência por ocorrência e conserva seu estado
  de quarentena. Sua delimitação conserva o risco T3 quando admissível. O
  reprodutor P3-B continua demonstrando históricos indistinguíveis e a
  possibilidade de envio incorreto em um deles.
- A consulta obrigatória confirma divergência financeira quando todas as
  folhas de protocolo duplicadas concordam integralmente e os campos
  financeiros conhecidos divergem de outra ocorrência. A consulta de lacunas
  pode resolver a duplicata quando o XML preservado coincide integralmente
  com uma via verificada após remover apenas a repetição comprovada do
  protocolo. A resolução vale para aquela fonte. Dados brutos e referências
  de ocorrências de autorização indeterminada ficam no backend.

### Roteiro privado após aprovação independente

Execute no kit conferido do hash aprovado. O script usa o banco
`financeiro-pi04-evidencias.db` e a pasta `pi04-evidencias` nos caminhos privados informados. Aponte
OLX_SPLIT para a partição congelada original de 194 grupos e OLX_CASES para as
interpretações ancoradas dos 120 pedidos de desenvolvimento, no formato de
evaluation.finance_data. O gate de bloqueio verifica o conjunto completo e
vincula seus hashes ao snapshot. Se os casos estiverem indisponíveis, o gate
fica pendente.

~~~bash
bash scripts/executar_pacote2c.sh conferir
bash scripts/executar_pacote2c.sh particao
bash scripts/executar_pacote2c.sh snapshot
bash scripts/executar_pacote2c.sh preflight
bash scripts/executar_pacote2c.sh bloqueio
bash scripts/executar_pacote2c.sh amostra
bash scripts/executar_pacote2c.sh projetar
~~~

Revise a amostra integrada e a viabilidade de prazo. Preencha localmente os
arquivos de autorização revisados a partir dos rascunhos de cada fase.

~~~bash
bash scripts/executar_pacote2c.sh autorizar amostra
bash scripts/executar_pacote2c.sh desenvolvimento
bash scripts/executar_pacote2c.sh autorizar desenvolvimento
bash scripts/executar_pacote2c.sh congelar
bash scripts/executar_pacote2c.sh reserva
bash scripts/executar_pacote2c.sh autorizar reserva
bash scripts/executar_pacote2c.sh projetar
~~~

Avance entre as fases após conferir os gates. Resultados a revisar incluem impedimentos efetivos, T3,
identificação, concorrência, erros de autorização, qualidade do
esclarecimento, tempo e throughput observado. Só compartilhe agregados
sanitizados. A projeção precisa do throughput medido na intervenção. O lote
oficial continua bloqueado até autorização expressa.
