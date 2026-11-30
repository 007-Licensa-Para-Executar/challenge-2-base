"""Carregamento e inferência em produção a partir do MLflow Model Registry."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import mlflow
import mlflow.exceptions
import mlflow.sklearn
from mlflow.tracking import MlflowClient


def resolve_tracking_uri(tracking_uri: str | None = None) -> str:
    """Resolve a URI de tracking priorizando argumento explícito e variável de ambiente."""
    return tracking_uri or os.environ.get("MLFLOW_TRACKING_URI") or "sqlite:///mlflow.db"


@dataclass
class LoadedModel:
    """Modelo carregado do Model Registry com metadados de linhagem."""

    pipeline: Any
    model_name: str
    alias: str
    version: str
    run_id: str
    tracking_uri: str
    val_f1_macro: float | None = None

    def predict(self, texts: list[str]) -> list[str]:
        """Executa predição de rótulos para uma lista de textos."""
        return [str(label) for label in self.pipeline.predict(texts)]

    def predict_proba(self, texts: list[str]) -> list[dict[str, float]]:
        """Retorna distribuição de probabilidades por classe para cada texto."""
        classes = [str(c) for c in self.pipeline.classes_]
        probs = self.pipeline.predict_proba(texts)
        return [
            {cls: float(prob) for cls, prob in zip(classes, row, strict=True)}
            for row in probs
        ]


def load_champion_model(
    model_name: str = "mlp-sentiment-classifier",
    tracking_uri: str | None = None,
    alias: str = "champion",
) -> LoadedModel:
    """Carrega o modelo promovido pelo alias no MLflow Model Registry."""
    uri = resolve_tracking_uri(tracking_uri)
    mlflow.set_tracking_uri(uri)
    client = MlflowClient(tracking_uri=uri)
    try:
        mv = client.get_model_version_by_alias(model_name, alias)
    except mlflow.exceptions.MlflowException as exc:
        raise FileNotFoundError(
            f"Modelo '{model_name}@{alias}' não encontrado no MLflow Registry ({uri})."
        ) from exc

    model_uri = f"models:/{model_name}@{alias}"
    pipeline = mlflow.sklearn.load_model(model_uri)
    run = client.get_run(mv.run_id)
    return LoadedModel(
        pipeline=pipeline,
        model_name=model_name,
        alias=alias,
        version=str(mv.version),
        run_id=mv.run_id,
        tracking_uri=uri,
        val_f1_macro=run.data.metrics.get("val_f1_macro"),
    )
