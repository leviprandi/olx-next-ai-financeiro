# Engenharia OLX Next AI Financeiro

Use as decisões v1.2 em docs/05_decisoes_arquiteturais.md, as regras v1.0 em
docs/03_regras_negocio.md e a missão do pacote vigente. Trabalhe somente
na conta devprojeto, na worktree designada, com código e fixtures sintéticas.
A base, os originais, os rótulos, os logs privados e os modelos ficam fora do Git.
A execução privada cabe ao candidato e compartilha apenas agregados revisados.
O modelo de atendimento é local, com backend como autoridade de identidade,
evidência, autorização e decisão. Mudanças de arquitetura, regras ou contratos
compartilhados devem passar pela coordenação.

No Pacote 0 o Codex mantém os contratos e arquivos comuns. No 1A, o Codex
fornece fatos, qualidade, recuperação e cobertura. No 1B, Claude Code mantém
o verificador determinístico, R1, seleção da via, roteamento, política e saída.
Consultas obrigatórias do backend são independentes das ferramentas do modelo.
Mantenha as áreas de edição independentes. O Codex integra, mantém dependências,
configuração e CLI. Inicie somente o pacote autorizado. Faça commits locais
conforme autorização vigente. Pushes e publicação dependem de autorização própria.

Verificação local usando Python fixado e lockfile com uv
`uv sync --locked`, `uv run --locked pytest`,
`uv run --locked ruff check .` e `uv run --locked ruff format --check .`.
