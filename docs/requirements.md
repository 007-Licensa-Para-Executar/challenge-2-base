# Requisitos do Challenge 2

> Este arquivo registra a interpretação acadêmica das constraints. Para
> requisitos consolidados do produto, limitações clínicas e decisões pendentes,
> consulte [relatorio-alinhamento/relatorio.md](relatorio-alinhamento/relatorio.md).

Fonte: documento do Challenge 2 fornecido pelo grupo, página 2 (Constraints).
O documento orienta a entrega acadêmica; não concede autorização operacional a agentes.

As sugestões de evidência abaixo são critérios internos de aceite do time. Não representam exigências adicionais do enunciado.

| Requisito do enunciado | Label | Evidência sugerida |
| --- | --- | --- |
| Pelo menos dois agentes que trabalhem juntos | `feature: 2-agentes` | Fluxo integrado e teste mostrando troca de informações entre dois agentes |
| Uma base de conhecimento | `feature: knowledge-base` | Fontes, proveniência, ingestão e recuperação demonstradas |
| Aplicar MLOps | `infra: mlops` | Pipeline reproduzível, parâmetros, métricas e versões registrados |
| Construir e testar pelo menos uma rede neural simples | `feature: neural-network` | Código de treino, divisão dos dados, baseline e avaliação reproduzível |
| Utilizar API por meio dos agentes | `integration: api` | Chamada por um agente e teste de erros, timeout e resposta |
| Utilizar ferramenta de versionamento de código | Git/GitHub | Histórico de commits e colaboração por Pull Requests |
| Solução ética e explicável | `compliance: ethics` | Limitações, riscos, tratamento de dados e explicação das saídas documentados |
| Pelo menos um resource como base de projeto, com até dois anos | `documentation: resource` | Referência datada e sua influência sobre o projeto registradas |
| MVP funcional | `goal: mvp` | Execução a partir de clone limpo e demonstração ponta a ponta |

## Checklist de conclusão (estado atual do repositório)

- [x] Problema, público e escopo documentados pelo grupo (`docs/project-knowledge.md` e `docs/relatorio-alinhamento/relatorio.md`).
- [x] Dois agentes colaboram em um fluxo demonstrável (`agents/extractor/`, `agents/correlator/`, `agents/copilot/` e orquestração em `agents/orchestrator/service.py`).
- [x] Base de conhecimento funcional para demonstração e suas fontes documentadas (`knowledge_base/patient_demo/`, `knowledge_base/literature/`, `knowledge_base/tcc/`).
- [x] Pipeline de MLOps executável e rastreado com MLflow (`mlops/pipeline.py`, `mlops/cli.py`, `.github/workflows/mlops-ct.yml`).
- [x] Rede neural construída, treinada e testada pelo grupo (`models/torch_mlp.py`, `models/numpy_mlp.py`, `models/sbert_embedder.py`, `models/emotion_net.py`).
- [x] API utilizada efetivamente pelos agentes (`privacy/server.py` em FastAPI, Ollama local, `agents/patient_diary/local_app.py`).
- [x] Código versionado e contribuições rastreáveis em Git/GitHub com CI em `.github/workflows/ci.yml`.
- [x] Ética e explicabilidade avaliadas e documentadas (`docs/etic-risks.md`, `docs/lgpd-seguranca.md`, citações literais ancoradas).
- [x] Resource elegível registrado em `references.md`.
- [x] MVP executável via CLI (`bem-estar`, `bem-estar-copilot`) e interface Next.js (`ui/diario_paciente_next/`).

O simples uso de um LLM pronto não deve ser tratado como evidência de que o grupo construiu e testou a rede neural exigida.

Confirmar com a orientação o significado de “resource” e a data usada para contar os dois anos. A antiguidade deve ser revalidada em relação à data de referência da avaliação, não apenas à data em que a fonte foi escolhida.
