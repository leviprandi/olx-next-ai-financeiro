# Agrupamento semiautomático dos 200 rotulados

Em 14/12/2026, o candidato autorizou a preparação e os commits locais desta
atividade. A branch independente `codex/agrupamento-rotulados` parte de
`eaa66ac0e4e50f1bae7c1b7bc3d44f612ab96701`. A referência integrada
`codex/pacote-2b` e os componentes examinados pelo Claude Code ficam
preservados. Foram usadas somente fixtures sintéticas na DEV. O Pacote 3
continua bloqueado e o E02 suspenso.

## Diagnóstico do fluxo existente

- O leitor do gabarito já valida as 200 linhas, IDs e ações. O fluxo 2B já
  lê os pedidos e cruza os IDs com o gabarito. A etapa manual restante era
  prover o mapa `Id_pedido,grupo`. O auxiliar reutiliza esses leitores. A
  leitura estrutural pode percorrer a origem privada completa para
  localizar IDs. Apenas os 200 rotulados entram nas propostas, na revisão e
  na partição.
- O congelador do Pacote 0 une grupos informados e duplicatas textuais
  normalizadas, usa seed `20261214`, busca uma divisão estratificada de
  aproximadamente 120/80 e seleciona até 20 casos de desenvolvimento. A
  etapa nova produz o CSV já aceito pelo congelador. Os formatos de
  `split.json`, amostra, marcador de conclusão, avaliação e métricas são os
  existentes.
- A reserva interna tem exposição histórica dos 200 rótulos e dos cenários
  já vistos. Ela não é completamente cega. Os critérios abaixo são fixados
  antes da primeira execução privada. Não use o desempenho do agente, a
  reserva ou os 7.800 oficiais para ajustá-los. O gabarito entra apenas no
  auxiliar local e na estratificação existente, sem participar da
  inferência de atendimento.

## Critérios da versão `olx-agrupamento-1`

| Resultado | Critério |
| --- | --- |
| Correlação suficientemente demonstrada | Mesmo protocolo canônico único em rótulos de envio, ou texto útil idêntico com indício como protocolo, CNPJ ou combinação de data e valor. Podem coexistir canais ou ações diferentes em um grupo. |
| Agrupamento preventivo preexistente | Textos idênticos após a normalização NFKC, caixa e espaços do congelador ficam juntos, inclusive duplicatas genéricas ou com decisões diferentes. A contagem distingue esse tratamento preventivo dos vínculos com evidência específica. |
| Correlação plausível para revisão | Protocolo literal compartilhado, protocolo do gabarito ancorado em texto, duas ou mais referências comuns que cubram pelo menos metade da união das listas, ou fornecedor explícito/CNPJ com mesma data e valor. Reformulações podem aparecer com RapidFuzz `ratio` de pelo menos 94/100, ambos os textos com pelo menos 40 caracteres e âncora financeira compatível. |
| Evidência insuficiente | Similaridade sem âncora, mero fornecedor/solicitante/área/ação em comum, reticências em listas ou informações incompletas que não sustentem os critérios anteriores. Esses pares ficam fora da folha. |

A comparação de texto novo usa NFC, caixa e espaços, preservando sinais,
acentos, números, pontuação, ordem, negações e correções. Datas e valores
para corroborar uma relação são extraídos somente de formas fechadas, como
datas explícitas com ano e valores com `R$`. Em comparações textuais, valores,
datas e protocolos divergentes ou qualificadores diferentes impedem usar
similaridade como evidência. Uma referência literal ou sobreposição por si
só ainda pode gerar uma linha marcada como conflitante para revisão.
Cada vínculo reúne casos para impedir vazamento entre partições. Isso não
deduplica linhas nem certifica que se trata do mesmo pagamento.

A folha traz um par representativo por par de grupos iniciais, motivos,
tamanho do bloco e sinalização de cadeia transitiva. Se mais de 200 relações
qualificarem, o auxiliar reporta o excesso e interrompe antes de produzir
uma revisão truncada ou congelar. Nesse caso, use um mapa revisado pelo
procedimento original a partir de evidências privadas ou decida como tratar
a revisão volumosa. Evite afrouxar os critérios para viabilizar uma divisão.

## Procedimento na conta pessoal

Use o kit completo versionado, pelo mesmo procedimento de transferência da
versão anterior. Confira os hashes informados na entrega e extraia em uma
pasta nova. O código não altera o banco financeiro. Reutilize dependências,
Python 3.14.11 e o cache da conta pessoal para executar offline.
Execute na raiz do kit extraído:

```bash
umask 077
uv sync --locked --offline
export OLX_BASE="$HOME/OLX/base-extraida"
export OLX_P2="$HOME/OLX/validacao-p2-9a2b9af"
export OLX_DB="${OLX_DB:-$OLX_P2/financeiro-p2.db}"
export OLX_GOLD="${OLX_GOLD:-$OLX_BASE/treino/respostas_treino.csv}"
if [ -z "${OLX_SPLIT:-}" ] && [ -e "$OLX_P2/split" ]; then
  export OLX_SPLIT="$OLX_P2/split"
fi
export OLX_SPLIT="${OLX_SPLIT:-$OLX_P2/pacote2b/split}"
export OLX_AGRUPAMENTO="$OLX_P2/agrupamento-rotulados"
# Se a partição congelada anterior estiver em outro caminho, ajuste OLX_SPLIT.

agrupar() {
  PYTHONPATH=src:. uv run --locked --offline python -m evaluation.agrupar_rotulados "$1" \
    --root "$OLX_BASE" --db "$OLX_DB" --gold "$OLX_GOLD" \
    --work "$OLX_AGRUPAMENTO" --split "$OLX_SPLIT" "${@:2}"
}

agrupar sugerir
```

Se já houver um split congelado e compatível, o auxiliar o preserva. Se os
rótulos usados nesse split estiverem disponíveis, acrescente ao comando
`--labels-existentes /caminho/privado/rotulos-agrupados.csv` para conferir
o hash, as ações, a amostra e os grupos. Sem esse CSV, a conferência cobre
a estrutura, os IDs e as classes, enquanto a prova histórica dos grupos
permanece pendente. Um split parcial ou divergente é bloqueado.

Para um split novo, abra apenas na conta pessoal
`$OLX_AGRUPAMENTO/revisao.csv`. Preencha somente a coluna `decisao` com
`juntar` ou `separar`. Os IDs nas colunas de referência aparecem como
strings JSON para preservar zeros e impedir conversões da planilha. A
comparação final aceita a folha reordenada e rejeita mudanças nos motivos,
textos ou IDs, linhas faltantes e decisões duplicadas. Dê atenção às
relações com indícios conflitantes e aos blocos transitivos. Uma decisão
`separar` que se torne contraditória por um caminho de junções bloqueia a
publicação.

```bash
agrupar congelar
```

Quando não for possível concluir toda a revisão, `agrupar congelar --conservador`
mantém em conjunto, por precaução, apenas blocos pendentes nos quais todos
os pares de grupos iniciais têm vínculo plausível ou aceito, com até 12
pedidos e sem vínculo pendente marcado como conflitante. As junções por
precaução ficam em contagem separada. Cadeias incompletas, blocos maiores,
indícios conflitantes ou decisões contraditórias exigem edição da mesma
folha. Se a divisão não puder conservar as três classes em ambas as
partições, o auxiliar interrompe sem separar grupos automaticamente.

O relatório agregado registra critérios, seed, tamanhos dos grupos,
volume de revisão, co-lotações preventivas, distribuição por classe,
hashes do CSV final e artefatos congelados, ausência de interseção e
integridade dos grupos. Revise o JSON antes de compartilhar.
`revisao.csv`, `plano.json`, `rotulos-agrupados.csv` e os arquivos da
partição ficam na conta pessoal. Para o procedimento 2B posterior, quando
ele for autorizado, aponte `OLX_SPLIT` para a partição já congelada e
`OLX_LABELS` para `$OLX_AGRUPAMENTO/rotulos-agrupados.csv`. O auxiliar
não inicia preflight financeiro, inferência, avaliação da reserva ou
lote oficial.

## Evidência sintética e limites

As regressões cobrem duplicatas úteis e genéricas, correlação entre
canais e ações distintas, protocolos em formatos equivalentes,
reformulações, sobreposição de listas, valores e datas que vetam
similaridades, negações e correções, transitividade, revisão conflitante,
preservação dos 200 IDs e rótulos, estratificação, verificação de hashes e
reprodução com a entrada reordenada.

Os limites de similaridade são critérios técnicos conservadores fixados
na DEV, sem validação nos pedidos reais. Paráfrases sem âncoras verificáveis
podem ficar de fora. O agrupamento reduz o risco de vazamento, com
cobertura limitada pelas evidências disponíveis. Nenhuma métrica privada
foi produzida na DEV.
