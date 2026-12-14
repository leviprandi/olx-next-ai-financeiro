# Pacote 1B — Agente, política e saída: estado e integração

Branch `codex/pacote-1b` (base `b9cf294`, atual `82a35c2`). Sem alteração de contratos,
dependências, configuração ou módulos do Codex. Verificação: `uv run --locked pytest`
(testes do 1B em `tests/p1b/`), `ruff check`, `ruff format --check`.

## Módulos (área de edição do 1B)

| Caminho | Responsabilidade |
| --- | --- |
| `agent/inference.py` | Adaptador Ollama só em `127.0.0.1`; confere tag, digest completo, quantização e origem local; `ScriptedBackend` para testes |
| `agent/interpretation.py`, `agent/temporal.py` | Interpretação estruturada, reconciliação semântica, correção única (D22), datas/valores determinísticos (IDP-03/04) |
| `agent/limits.py` | Limites D22 com tetos rígidos (sem campo que desligue controle) |
| `agent/investigation.py` | Roteador objetivo, quatro ferramentas restritas, validação de argumentos contra os indícios do pedido, Gate 1, resumos opacos, orçamento e parada por falta de progresso |
| `agent/pipeline.py` | Fast Path / Investigation Path e fail-closed por pedido |
| `policy/verifier.py`, `policy/clues.py` | IDP-06, compatibilidade por indício, lacunas, R1 (AUT-02), seleção de via (QDD-05), motivos investigáveis |
| `policy/authorization.py`, `policy/decision.py`, `policy/directory.py` | RN01/RN02/OPR-06, precedência OPR-02, R2/PRI-04 |
| `output/templates.py` | Rascunhos, validação de saída (dados bancários, vazamento, linhas), justificativa, `PredictionRow` |
| `execution/store.py`, `execution/runner.py` | SQLite de execução, fila, checkpoint de interpretação, retomada, exportação validada |
| `evaluation/p1b/` | Suítes e avaliadores da interpretação e fumaça fim a fim |

## Necessidades de integração (para o Codex; nada foi alterado unilateralmente)

1. **Cadastro** (`policy/directory.py::OrgDirectory`): `default_cost_center`, `center_owner`,
   `supplier_name`. O 1A deve implementar sobre o SQLite financeiro. O vocabulário de
   `department_id` deve coincidir com o de `center_owner` (a exceção de folha usa
   `PolicyConfig.payroll_departments`, hoje `{"RH","Finanças"}`).
2. **Convenção de escopo de `DataIssue.scope`**: o verificador só considera um defeito
   comprovadamente sem relação com o pedido quando `scope` é `protocolo:<valor>` e difere do
   protocolo pedido; qualquer outro valor (inclusive `None`) é tratado como relevante e
   impede identificação única e ausência conclusiva. Confirmar/ampliar com o 1A (falsa
   ambiguidade, encaminhamento B).
3. **Registros obrigatórios**: o contrato não consegue expressar via inválida, consulta
   obrigatória incompleta ou divergência entre cópias sem `DataIssue`. Nesses casos o
   verificador lança `VerificationError` (escalonamento seguro com `QUALIDADE_INSUFICIENTE`,
   `CONFLITO_FINANCEIRO` ou `FALHA_TECNICA`). O 1A deve registrar `DataIssue`
   (`INVALID_FIELD`, `MATERIAL_CONFLICT`, `LOOKUP_FAILURE`) e ligá-los a `CoverageRecord.issue_ids`
   e `PaymentCandidate.issue_ids` para que a decisão seja expressa no contrato.
4. **Cobertura**: ao menos uma consulta com `required=True`; falha obrigatória exige
   `issue_ids`. Consultas de ferramentas entram como `required=False`.
5. **Ferramentas** (`FinancialTools`): aplicar o escopo de identidade do `ToolContext`; devolver
   `candidates` completos (com ocorrências) e `issues`/`coverage` coerentes com `RetrievalResult`
   (a fusão valida os invariantes e rejeita incoerência). `consultar_ocorrencias` pode devolver
   ocorrências em `occurrences`, associadas ao candidato consultado.
6. **`Arquivo`**: usa `SourceRef.file_id` da via selecionada; deve ser o nome/ID final esperado
   no CSV. **Valores**: a comparação com o pedido usa magnitude (o sinal do layout não entra).
7. **Execução**: `ExecutionStore`/`BatchRunner` esperam um `load_request(id) -> Request`
   fornecido pela CLI/ingestão. A configuração congelada (modelo, digest, prompts, limites,
   snapshot) é registrada por hash; mudança exige `allow_config_change`.
8. **CLI/benchmark privado**: `evaluation/p1b/*` é independente de `evaluation/benchmark.py`
   (apenas importa `score`). Nenhum arquivo do Codex foi modificado.

## Limitações conhecidas

- Interpretação validada só em fixtures sintéticas; a generalização a pedidos reais é desconhecida.
- Reconciliação de estados depende de marcadores textuais em PT-BR (`corrigindo`, `na verdade`,
  `não`, `ou`); fraseados sem marcador dependem apenas do modelo.
- Fornecedor, CNPJ e centro mencionados não são conferidos pelo verificador (dependem da
  resolução de entidades do 1A); só protocolo, valor e data são comparados com o pedido.
- Ferramentas, Gate 1 e investigação foram testados com mocks; nenhuma investigação real contra
  dados do 1A. Ganho da investigação não foi medido.
- Rascunho de pedido de informação usa um modelo fixo; texto livre por LLM não foi adotado.
- A determinação de `pedir_informacao` por intenção `outra` mal classificada é segura, mas pode
  reduzir automação em pedidos com instruções embutidas.
