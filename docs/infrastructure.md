# Infraestrutura inicial

> **Snapshot de 22/10/2026:** este documento registra uma verificação histórica
> da organização e da branch. Consulte o estado atual do repositório e o GitHub
> antes de tratar proteção de branch, CI, equipe ou permissões como concluídas.

## Preparado

- Repositório privado na organização `007-Licensa-Para-Executar`.
- Branch principal `main` e .gitignore padrão para Python.
- Oito labels específicas das exigências.
- Diretórios agents, knowledge_base, mlops, models e docs.
- Requisitos rastreáveis, roteiro de oito semanas e template de Pull Request.
- [Project privado da organização](https://github.com/orgs/007-Licensa-Para-Executar/projects/1), vinculado ao repositório, com visualização Kanban (Board) e quatro opções no campo Status.

## Pendências reais

### Proteção da main

A API do GitHub recusou a consulta de branch protection e de rulesets por limitação do plano no repositório privado. Não há confirmação de proteção ativa.

Para organizações, proteção em repositórios privados requer GitHub Team ou Enterprise. Manter o repositório privado até decisão do proprietário sobre o plano.

Depois de habilitar o recurso, configurar:
- Pull Request obrigatório.
- Uma aprovação de outra pessoa.
- Descartar aprovações obsoletas após novos commits.
- Aplicar as regras também a administradores, sem bypass.
- Bloquear force pushes e deleção da branch.
- Exigir resolução das conversas.
- Acrescentar checks obrigatórios somente depois que um CI real existir.

O scaffolding inicial é a exceção de bootstrap solicitada pelo proprietário. Alterações futuras devem passar por PR.

Referência: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches

### GitHub Project

Após a atualização das permissões do PAT, foram criados e verificados pela API:
- Project privado pertencente à organização, número 1.
- Associação ao repositório challenge-2-base.
- Visualização Kanban com layout Board.
- Campo Status com Todo, In Progress, In Review e Done, nessa ordem.

O agrupamento visual por Status ainda não foi confirmado. A API pública utilizada não permite configurar esse agrupamento; o navegador interno está sem login e o acesso ao navegador autenticado depende de permissões de Acessibilidade e Gravação de Tela no macOS. Ao abrir o quadro autenticado, verificar **Group by → Status** e salvar a visualização, caso necessário.

[Segurança e permissões recomendadas](access.md).

### Time

Foram observados três usuários com acesso: um administrador e dois com leitura. Confirmar os seis integrantes e conceder permissões de contribuição adequadas antes de distribuir tarefas. Os acessos existentes não foram alterados.

### Aplicação e CI (estado atual)

O repositório evoluiu além do snapshot inicial de 22/10/2026:
- **Aplicação Python (`pyproject.toml`, Python `>=3.12,<3.13`, `uv`):** CLIs `bem-estar`, `bem-estar-extract`, `bem-estar-copilot`, `bem-estar-agent2`, `bem-estar-train`, `bem-estar-evaluate`, `bem-estar-rag-evaluate`, `bem-estar-route-evaluate`, `bem-estar-dataset` e `bem-estar-mlops`.
- **Serviços e agentes:** Agente 1 (`agents/extractor/`), Agente 2 (`agents/correlator/` e `agents/copilot/`), orquestração LangGraph (`agents/orchestrator/service.py`), API FastAPI de pseudonimização (`privacy/server.py`) e servidor local do diário (`agents/patient_diary/local_app.py`).
- **Interface web:** Next.js `16.4.6` + React `19.3.1` em `ui/diario_paciente_next/` (`/`, `/cadastro`, `/diario`, `/psicologa`, `/psicologa/impactbench`).
- **CI/CD e Deploy:** workflows em `.github/workflows/` (`ci.yml` com matriz Ubuntu/macOS/Windows + job `frontend`, `mlops-ct.yml`, `observability-benchmark.yml`, `deploy-azure-staging.yml`) e empacotamento em `deploy/Dockerfile` e `deploy/hosted-demo-compose.yml`. Consultar `README.md` e `docs/evaluation-results.md` para detalhes de execução e métricas.
