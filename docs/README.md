# Índice Mestre de Documentação do Projeto

O [contrato da demonstração integrada](contrato-integracao-agentes.md) descreve o fluxo executável de diário, roda e chat, com os passos para rodá-lo localmente.

Bem-vindo à documentação técnica do **Diário Psicológico Assistido & Copiloto Clínico Multiagente**. 

Este repositório foi projetado para atender com excelência às **9 Constraints do Challenge 2**, fornecendo guias modulares passo a passo para que você abra o documento correspondente e saiba exatamente o que fazer, como codificar, como testar e quais referências científicas seguir.

## Documento consolidado de requisitos

Para o alinhamento atual do produto, use como referência principal o [relatório consolidado v2.1](relatorio-alinhamento/relatorio.md). A versão consolidada define seis macrotemas, dois agentes locais e distingue requisitos pretendidos das capacidades efetivamente implementadas.

Os documentos técnicos abaixo podem conter propostas, detalhes históricos ou nomes de implementação anteriores. Onde houver divergência, prevalece o relatório consolidado.

---

## 🗺️ Mapa de Navegação Rápida para Desenvolvedores

### 1. Visão Arquitetural e Governança
* [**`project-knowledge.md`**](project-knowledge.md): Visão panorâmica do ecossistema, fluxo de 4 camadas e fronteiras clínicas.
* [**`etic-risks.md`**](etic-risks.md): Governança ética, conformidade com CFP/LGPD, mitigação de riscos de LLMs e matriz de risco textual.
* [**`references.md`**](references.md): Bibliografia científica e recursos técnicos elegíveis (janela 2024–2026: JAMA, arXiv, PsychAdapter, MIT ImpactBench).
* [**`roadmap.md`**](roadmap.md): Roteiro de 8 semanas e matriz de evidências verificáveis para o MVP.

---

### 2. Guias de Implementação dos Agentes
* [**`agente-1-flow.md`**](agente-1-flow.md): **Fluxo de Processamento do Agente 1 (Roda Sunburst e Subtemas)**.
  - *O que faz:* Diagrama de fluxo de ponta a ponta, integração com a Rede Neural MLP (6 temas com percentuais `%`), motor da Roda de Bem-Estar (máx 24 subtemas), dinâmica de rotação e comparativo longitudinal semanal/mensal para psicólogos.
* [**`agente1.md`**](agente1.md): **Agente 1 (Decompositor Temático e Evidências Literais)**.
  - *O que faz:* Recebe o tema da Rede Neural, decompõe em subtemas (`Irmão`, `Pai`), mapeia citações literais exatas com índices de caractere e carimbos de áudio.
  - *Código:* `agents/extractor/service.py` e contratos Pydantic.
* [**`agente2.md`**](agente2.md): **Agente 2 (Analista Longitudinal e Copiloto RAG)**.
  - *O que faz:* Resume o histórico autorizado, calcula comparações factuais e consulta fontes normativas/TCC com citações; orquestração integrada via LangGraph em `agents/orchestrator/service.py`.
  - *Código:* `agents/correlator/service.py`, `agents/copilot/service.py` e `agents/orchestrator/service.py`.

---

### 3. Guias de Inteligência Artificial e Dados
* [**`dossie-tecnico-rede-neural.md`**](dossie-tecnico-rede-neural.md): **Dossiê Técnico e Teórico da Rede Neural (Master Reference)**.
  - *O que faz:* Formalização matemática completa, dedução do gradiente da Softmax/Cross-Entropy, embeddings semânticos com SBERT (`SBERTEmbedder`), dualidade NumPy puro vs PyTorch, calibração e saída percentual para os 6 temas.
* [**`neural-network-flow.md`**](neural-network-flow.md): **Fluxograma e Funcionamento da Rede Neural**.
  - *O que faz:* Diagramas de fluxo de ponta a ponta (inferência com SBERT e treino), formulação matemática, cálculo de percentuais (`%`) para os 6 temas, comparação MLP vs RNN/LSTM/GRU, normalizações e resolução de gradientes.
* [**`rede-neural.md`**](rede-neural.md): **Rede Neural MLP (Classificador dos 6 Temas Clínicos com SBERT)**.
  - *O que faz:* Multi-Layer Perceptron construído e treinado sobre embeddings SBERT (384d) para identificar e atribuir percentuais (`%`) aos 6 temas (`autopercepcao`, `vinculos`, `desempenho`, `fisico`, `rupturas`, `outros`) após receber o diário. Implementações completas em PyTorch e em NumPy puro.
  - *Código:* `models/sbert_embedder.py`, `models/torch_mlp.py`, `models/numpy_mlp.py`, `models/train.py` e `models/predictor.py`.
* [**`embeedings.md`**](embeedings.md): **Estratégia de Representação Vetorial e Embeddings (SBERT)**.
  - *O que faz:* Justifica a adoção do SBERT (`intfloat/multilingual-e5-small` como padrão atual, e referência histórica a `paraphrase-multilingual-MiniLM-L12-v2`) em substituição ao TF-IDF na rede neural e no RAG.
* [**`banco-vetorial.md`**](banco-vetorial.md): **Armazenamento Local e Recuperação Vetorial**.
  - *O que faz:* Documenta SQLite, recuperação BM25 e o backend E5 local, distinguindo o demonstrador atual de um índice vetorial futuro.
  - *Código:* `agents/copilot/storage.py` e `agents/copilot/retriever.py`.
* [**`rag-mvp-integrado-rede.md`**](rag-mvp-integrado-rede.md): **Demonstrador de RAG integrado à rede temática**.
  - *O que faz:* Documenta o fluxo executável com BM25, E5 local opcional, evidências literais e limites do protótipo.
* [**`dataset-personas.md`**](dataset-personas.md): **Síntese de Dados e Personas Clínicas (PsychAdapter & Ulster)**.
  - *O que faz:* Geração ética de relatos sintéticos parametrizados pelo Big Five (OCEAN) e arquétipos de sofrimento para treino e teste cego.
  - *Código:* `data/synthetic_generator.py`.

---

### 4. Interface e Operações
* [**`impactbench-dashboard-spec.md`**](impactbench-dashboard-spec.md): **Especificação da Interface do Psicólogo**.
  - *O que faz:* Define a experiência do painel clínico, os seis temas (`Autopercepção`, `Vínculos`, `Desempenho`, `Físico`, `Rupturas`, `Outros`), subtemas, evidências literais, tarefas e o briefing citado pelo Agente 2.
  - *Estado:* Implementação prototipal ativa em `ui/diario_paciente_next/` (rotas `/`, `/cadastro`, `/diario`, `/psicologa` e `/psicologa/impactbench`).
* [**`mlops-pipeline.md`**](mlops-pipeline.md): **Esteira de MLOps (uv, GitHub Actions e MLflow)**.
  - *O que faz:* descreve a rodada real: SQLite (`sqlite:///mlflow.db`), artefatos, gate por F1 macro e os workflows de CI/CT no GitHub Actions.
  - *Código:* `mlops/pipeline.py`, `mlops/tracker.py` e [`mlops.md`](mlops.md).

- [Avaliação e observabilidade](observabilidade.md)
