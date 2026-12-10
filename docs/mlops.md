# MLOps e rede neural: arquitetura e rastreamento

Este documento descreve o pipeline implementado para o **Challenge 2 - Bem-Estar**. Ele cobre o rastreamento reproduzível (`infra: mlops`) executado pelo comando `bem-estar-mlops`.

> [!NOTE]
> **Separação entre a esteira de sentimento (`bem-estar-mlops`) e a Rede Neural Temática principal (`models/train.py`):**
> A rede neural temática principal do projeto foi migrada para embeddings densos **SBERT** (`models/sbert_embedder.py`, substituindo o TF-IDF) e classifica os diários entre os **6 temas** (`autopercepcao`, `vinculos`, `desempenho`, `fisico`, `rupturas`, `outros`) atribuindo percentuais (`%`), conforme detalhado em [`docs/rede-neural.md`](rede-neural.md) e [`docs/dossie-tecnico-rede-neural.md`](dossie-tecnico-rede-neural.md). O comando legado `bem-estar-mlops` (`mlops/pipeline.py` + `models/neural_net.py`) permanece abaixo exclusivamente para o gate de MLOps sobre `expected.sentimento` nos relatos sintéticos.

Os rótulos de `data/synthetic/` estão com `annotation_status: unreviewed`. O gate abaixo é um critério de engenharia para publicar um artefato. Ele não valida uso clínico nem qualidade da anotação.

---

## 1. Visão geral

O comando `bem-estar-mlops` lê o split `dev`, treina um baseline e uma rede, registra a rodada no MLflow e só publica o modelo quando o F1 macro da validação passa no gate. O holdout entra apenas na avaliação cega.

No modo contínuo (`--continuous`), o pipeline também compara o candidato com o `@champion` atual, verifica mudança no hash do dataset ou drift vocabular/de confiança e valida o carregamento em produção diretamente do Model Registry.

```mermaid
flowchart TD
    A["data/synthetic/dev.jsonl<br/>SHA-256"] --> B["Divisão estratificada<br/>treino e validação"]
    B --> C["Baseline<br/>classe mais frequente"]
    B --> D["TF-IDF e MLP<br/>32 e 16 neurônios, ReLU"]
    C --> E["F1 macro na validação"]
    D --> E
    E --> F{"F1 macro >= baseline,<br/>limiar e (opcional) @champion"}
    F -->|Promovido| G["Model Registry<br/>alias @champion"]
    F -->|Recusado| H["Métricas, matriz e perfil<br/>ficam no run sem promoção"]
    G --> J["Serving e monitoramento<br/>mlops/registry.py + drift"]
    D --> I["Opcional: holdout.jsonl<br/>não altera o gate"]
```

---

## 2. Componentes

### `models/`

- [`models/baseline.py`](../models/baseline.py): `SentimentBaselineClassifier`, um `DummyClassifier` da classe mais frequente.
- [`models/neural_net.py`](../models/neural_net.py): `SentimentNeuralNetClassifier`, TF-IDF com n-gramas 1-2 e `MLPClassifier`.
- [`models/metrics.py`](../models/metrics.py): acurácia, F1 macro, precisão, recall e relatório, usados pelos dois modelos.

A rede classifica o campo `expected.sentimento` dos relatos sintéticos. Ela não substitui o extrator em `agents/extractor/`, que continua usando o modelo de linguagem e o VADER.

### `mlops/`

- [`mlops/config.py`](../mlops/config.py): configuração tipada. O limiar padrão de promoção é `min_f1_macro = 0.25`, com suporte a `promote_alias`, `require_beat_champion` e limiares de drift.
- [`mlops/data.py`](../mlops/data.py): leitura do JSONL e SHA-256 do arquivo.
- [`mlops/gate.py`](../mlops/gate.py): promove quando o F1 macro da validação é maior ou igual ao do baseline, ao limiar e (quando `require_beat_champion` está ativo) ao `@champion` atual.
- [`mlops/store.py`](../mlops/store.py): para um tracking `sqlite:///...`, cria o diretório irmão `<banco>-artifacts`.
- [`mlops/tracker.py`](../mlops/tracker.py): abre o run, registra parâmetros, métricas, figura, `reference_profile.json` e, só na promoção, publica o modelo no Registry atribuindo o alias (`champion` por padrão). Uma exceção encerra o run como `FAILED`.
- [`mlops/monitoring.py`](../mlops/monitoring.py): extrai o perfil vocabular/estatístico de referência no treino e detecta drift em textos recentes (`oov_rate` e `low_confidence_rate`).
- [`mlops/registry.py`](../mlops/registry.py): carrega o modelo promovido pelo alias (`models:/mlp-sentiment-classifier@champion`) para inferência em produção (`load_champion_model`).
- [`mlops/continuous.py`](../mlops/continuous.py): orquestra o ciclo contínuo (CT), decidindo pelo retreinamento quando não há `@champion`, quando o hash do dataset muda ou quando há drift, e validando o serving ao final.
- [`mlops/pipeline.py`](../mlops/pipeline.py): orquestra a rodada de treino, avaliação e promoção.
- [`mlops/cli.py`](../mlops/cli.py): comando `bem-estar-mlops` (registrado em `pyproject.toml`).
- [`mlops/plots.py`](../mlops/plots.py): matriz de confusão.

O resultado da promoção fica na tag `promoted` e na métrica `promoted`. Ele não entra como hiperparâmetro.
A promoção é apenas um gate de engenharia sobre sentimento sintético; não autoriza uso clínico, inferência em pacientes reais ou substituição da revisão profissional.

---

## 3. Como executar

```sh
uv run bem-estar-mlops --holdout
```

Para rodar o ciclo de produção contínua (CT + verificação de serving) e testar inferência diretamente do Model Registry:

```sh
uv run bem-estar-mlops --continuous --holdout --beat-champion
uv run bem-estar-mlops --serve-check "Hoje me senti tranquilo após conversar."
```

Parâmetros:

- `--split`: split de treino. Só `dev` é aceito, para o holdout permanecer cego.
- `--holdout`: avalia `data/synthetic/holdout.jsonl` sem usá-lo no gate.
- `--seed`: semente, padrão 42.
- `--max-iter`: iterações do MLP, padrão 200.
- `--min-f1`: F1 macro mínimo na validação, padrão 0.25.
- `--tracking-uri`: padrão `sqlite:///mlflow.db`. Os arquivos da rodada ficam em `mlflow-artifacts/`, ao lado do banco.
- `--promote-alias`: alias atribuído ao modelo promovido no Model Registry (padrão `champion`).
- `--beat-champion`: exige superar ou igualar o F1 macro do `@champion` atual para promover.
- `--continuous`: executa o ciclo de produção contínua (verifica `@champion`, mudança de dataset, drift e valida serving).
- `--force`: força retreinamento no modo `--continuous` mesmo sem mudança de dados ou drift.
- `--serve-check`: carrega o modelo promovido pelo alias no Registry e imprime predição e probabilidades para o texto informado.
- `--output`: grava o sumário JSON.

Para inspecionar a rodada:

```sh
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db
```

Abra `http://127.0.0.1:5000`. O banco e o diretório de artefatos são locais e estão no `.gitignore`.

---

## 4. Integração e treinamento contínuos

- [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) roda `uv sync --locked`, `ruff check .`, treino leve da rede temática (`models.train --embedder clinical --epochs 1`), `uv run pytest -q`, smokes de shell (`tests.smoke_shell`, `tests.smoke_rag_shell`) e `uv build` em Ubuntu, macOS e Windows, além do job `frontend` em `ui/diario_paciente_next/`. `tests/test_mlops.py` cobre o ciclo, o gate, o registry com alias `@champion`, o carregamento de serving, a detecção de drift, o loop contínuo, o diretório de artefatos, a reprodutibilidade da semente e o status `FAILED`.
- [`.github/workflows/mlops-ct.yml`](../.github/workflows/mlops-ct.yml) executa o fluxo de **Continuous Training** (agendado semanalmente, manual ou em mudanças em `mlops/`, `models/` e `data/synthetic/`), rodando `--continuous --holdout --beat-champion`, validando `--serve-check` e publicando os artefatos da execução.
