# Guia prático de MLOps

> Este guia é complementar a [mlops.md](mlops.md), que descreve contrato,
> componentes e gate do pipeline.

## 1. O que está no repositório

O pipeline executável está em `mlops/` e os modelos em `models/`. O contrato operacional, o gate e os comandos estão em [`docs/mlops.md`](mlops.md).

Arquivos principais:

- `mlops/pipeline.py` orquestra a rodada de treino, avaliação e promoção.
- `mlops/continuous.py` coordena o ciclo contínuo (CT), checando `@champion`, hash do dataset, drift e serving.
- `mlops/monitoring.py` gera o `reference_profile.json` e detecta drift vocabular (`oov_rate`) e de confiança (`low_confidence_rate`).
- `mlops/registry.py` carrega o modelo promovido pelo alias (`models:/mlp-sentiment-classifier@champion`) para inferência.
- `mlops/tracker.py` fala com o MLflow e gerencia aliases no Model Registry.
- `mlops/store.py` coloca os artefatos ao lado do SQLite.
- `models/neural_net.py` e `models/baseline.py` treinam e avaliam.
- `pyproject.toml` e `uv.lock` fixam o ambiente e expõem o comando `bem-estar-mlops`.
- `.github/workflows/ci.yml` roda Ruff, Pytest e o build.
- `.github/workflows/mlops-ct.yml` automatiza o retreinamento contínuo e a verificação de serving.

Uma rodada com a mesma semente e o mesmo hash de `data/synthetic/dev.jsonl` repete as métricas de validação. O MLflow guarda parâmetros, a curva de perda, o F1 macro, a matriz de confusão, o perfil de referência e, quando o gate aprova, uma versão no Model Registry com alias `@champion`.

## 2. Ciclo da rodada

1. O desenvolvimento segue em branches `feat/*`, com o histórico no Git.
2. O GitHub Actions executa Ruff e Pytest, inclusive `tests/test_mlops.py`.
3. `uv run bem-estar-mlops --continuous --holdout --beat-champion` verifica se há `@champion`, se o dataset mudou ou se houve drift; quando necessário, treina o baseline e o MLP no split `dev`.
4. O tracking `sqlite:///mlflow.db` grava as tabelas no banco e os arquivos em `mlflow-artifacts/`.
5. O modelo entra no registry com o nome `mlp-sentiment-classifier` e alias `@champion` somente se o F1 macro da validação cobre o baseline, o limiar de 0.25 e (com `--beat-champion`) o champion anterior.
6. `uv run bem-estar-mlops --serve-check "texto"` valida a inferência carregando diretamente `models:/mlp-sentiment-classifier@champion`.
7. A interface local é `uv run mlflow ui --backend-store-uri sqlite:///mlflow.db`.

O holdout pode ser medido com `--holdout`. Essa medida não altera a promoção.

## 3. Comandos

```bash
uv sync --locked --python 3.12
uv run ruff check .
uv run pytest -q
uv run bem-estar-mlops --continuous --holdout --beat-champion
uv run bem-estar-mlops --serve-check "Hoje me senti tranquilo após conversar."
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db
```

## 4. CI e CT

O workflow de integração contínua é [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), que sincroniza o lock, roda `ruff check .`, treina a rede temática em modo leve (`--embedder clinical --epochs 1`), executa `pytest -q`, valida os entrypoints (`bem-estar --help`, `bem-estar-mlops --help`), roda os smokes de shell (`tests.smoke_shell`, `tests.smoke_rag_shell`) e `uv build` em Ubuntu, macOS e Windows, além do job `frontend` em `ui/diario_paciente_next/`. O workflow de treinamento contínuo é [`.github/workflows/mlops-ct.yml`](../.github/workflows/mlops-ct.yml), que executa o ciclo `--continuous`, valida o `--serve-check` e publica os artefatos da execução. Os modelos do extrator continuam simulados no CI; o treino da rede deste pipeline acontece dentro do Pytest num banco temporário.

## 5. Referências

1. [Documentação do MLflow](https://mlflow.org/docs/latest/index.html)
2. [Documentação do uv](https://docs.astral.sh/uv/)
3. [GitHub Actions para Python](https://docs.github.com/en/actions/automating-builds-and-tests/building-and-testing-python)


O GitHub Actions usa um banco SQLite novo a cada execução. Os artefatos
publicados registram aquela rodada. A comparação com um champion anterior
requer reutilizar o mesmo backend MLflow. O monitoramento de drift é
exercitado pela função Python que recebe `recent_texts`. O workflow atual
aciona o treino pela disponibilidade do champion e pela versão do dataset.
