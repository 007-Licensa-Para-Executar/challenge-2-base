"""Configuração tipada para experimentos e pipelines de MLOps."""

from __future__ import annotations

from pydantic import BaseModel, Field


class MLOpsConfig(BaseModel):
    """Parâmetros de execução do pipeline de MLOps e treinamento da rede neural."""

    experiment_name: str = Field(
        default="diario-emocional-sentimentos",
        description="Nome do experimento no MLflow",
    )
    model_name: str = Field(
        default="mlp-sentiment-classifier",
        description="Identificador do modelo no Model Registry",
    )
    split: str = Field(
        default="dev",
        description="Split usado no treino. O holdout fica reservado à avaliação cega.",
    )
    test_size: float = Field(
        default=0.25,
        ge=0.1,
        le=0.5,
        description="Proporção da divisão de validação",
    )
    random_seed: int = Field(
        default=42,
        description="Semente aleatória para reprodutibilidade estrita",
    )
    hidden_layer_sizes: list[int] = Field(
        default=[32, 16],
        description="Topologia das camadas ocultas do MLP",
    )
    alpha: float = Field(
        default=0.01,
        ge=0.0,
        description="Termo de regularização L2 da rede neural",
    )
    learning_rate_init: float = Field(
        default=0.001,
        gt=0.0,
        description="Taxa inicial de aprendizado",
    )
    max_iter: int = Field(
        default=200,
        ge=10,
        description="Número máximo de épocas/iterações",
    )
    max_features: int = Field(
        default=300,
        ge=50,
        description="Vocabulário máximo do TF-IDF",
    )
    tracking_uri: str = Field(
        default="sqlite:///mlflow.db",
        description="URI de tracking do MLflow (SQLite local ou servidor remoto)",
    )
    evaluate_holdout: bool = Field(
        default=False,
        description="Se verdadeiro, realiza teste cego final no split holdout",
    )
    min_f1_macro: float = Field(
        default=0.25,
        ge=0.0,
        le=1.0,
        description="F1 macro mínimo na validação para promover o modelo",
    )
    promote_alias: str = Field(
        default="champion",
        description="Alias atribuído no Model Registry ao modelo promovido",
    )
    require_beat_champion: bool = Field(
        default=False,
        description="Exige superar ou igualar o F1 macro do champion atual no Registry",
    )
    drift_oov_threshold: float = Field(
        default=0.45,
        ge=0.0,
        le=1.0,
        description="Taxa máxima de tokens fora do vocabulário antes de sinalizar drift",
    )
    drift_low_conf_threshold: float = Field(
        default=0.40,
        ge=0.0,
        le=1.0,
        description="Taxa máxima de predições de baixa confiança antes de sinalizar drift",
    )
    low_confidence_cutoff: float = Field(
        default=0.45,
        ge=0.0,
        le=1.0,
        description="Limiar de probabilidade abaixo do qual a predição é incerta",
    )
