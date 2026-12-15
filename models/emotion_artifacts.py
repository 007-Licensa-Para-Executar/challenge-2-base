"""Resolução explícita dos artefatos do classificador emocional.

Variáveis de ambiente (relativas à raiz do repositório ou absolutas):

- ``EMOTION_MODEL_DIR``: diretório com ``emotion_classifier.joblib``.
  Ex.: ``dist/emotion-v2/baseline_tfidf``.
- ``EMOTION_MODEL_PROFILE`` (opcional): atalho usado se ``EMOTION_MODEL_DIR``
  estiver vazio. Perfis: ``baseline_tfidf`` (aliases com hífen).

Sem variáveis: comportamento legado — tenta ``dist/emotion_classifier.joblib`` e,
se ausente, permite contingência de 14 frases (fallback explícito só nesse modo).

Perfil experimental configurado **não** cai na contingência em silêncio.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from models.emotion_net import EKMAN_LABELS, EmotionPipeline

EMOTION_JOBLIB_NAME = "emotion_classifier.joblib"
DEFAULT_REL_DIR = "dist"
BASELINE_TFIDF_REL = "dist/emotion-v2/baseline_tfidf"

PROFILE_DIRS: dict[str, str] = {
    "baseline_tfidf": BASELINE_TFIDF_REL,
    "baseline-tfidf": BASELINE_TFIDF_REL,
}

DIR_LABELS: dict[str, str] = {
    DEFAULT_REL_DIR: "default",
    BASELINE_TFIDF_REL: "baseline-tfidf",
}

# Dimensão esperada do treino Emotion-v2 TF-IDF (train_emotion defaults).
BASELINE_TFIDF_N_FEATURES = 5000


@dataclass(frozen=True)
class EmotionArtifactPaths:
    root: Path
    model_dir: Path
    model_path: Path
    selected: str
    configured_explicitly: bool
    allows_contingency_fallback: bool

    def public_status(
        self,
        *,
        ready: bool | None = None,
        compatible: bool | None = None,
    ) -> dict[str, object]:
        status: dict[str, object] = {
            "selected": self.selected,
            "configuredExplicitly": self.configured_explicitly,
        }
        if ready is not None:
            status["ready"] = ready
        if compatible is not None:
            status["compatible"] = compatible
        return status


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _normalize_rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def label_for_emotion_dir(model_dir: Path, root: Path | None = None) -> str:
    root = root or repo_root()
    rel = _normalize_rel(model_dir, root)
    if rel in DIR_LABELS:
        return DIR_LABELS[rel]
    for known, label in DIR_LABELS.items():
        if rel.endswith(known) or rel.rstrip("/").endswith(known):
            return label
    return "custom"


def resolve_emotion_model_dir(
    *,
    root: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[Path, str, bool]:
    """Retorna (model_dir, selected_label, configured_explicitly)."""
    root = root or repo_root()
    environ = env if env is not None else os.environ
    raw_dir = (environ.get("EMOTION_MODEL_DIR") or "").strip()
    raw_profile = (environ.get("EMOTION_MODEL_PROFILE") or "").strip().lower()
    configured = bool(raw_dir or raw_profile)

    if raw_dir:
        candidate = Path(raw_dir)
        model_dir = candidate if candidate.is_absolute() else (root / candidate)
    elif raw_profile:
        if raw_profile not in PROFILE_DIRS:
            known = ", ".join(sorted(set(PROFILE_DIRS)))
            raise ValueError(
                f"EMOTION_MODEL_PROFILE inválido: {raw_profile!r}. Use um de: {known}."
            )
        model_dir = root / PROFILE_DIRS[raw_profile]
    else:
        model_dir = root / DEFAULT_REL_DIR

    model_dir = model_dir.resolve()
    return model_dir, label_for_emotion_dir(model_dir, root), configured


def resolve_emotion_artifact_paths(
    *,
    root: Path | None = None,
    env: dict[str, str] | None = None,
) -> EmotionArtifactPaths:
    root = (root or repo_root()).resolve()
    model_dir, selected, configured = resolve_emotion_model_dir(root=root, env=env)
    return EmotionArtifactPaths(
        root=root,
        model_dir=model_dir,
        model_path=model_dir / EMOTION_JOBLIB_NAME,
        selected=selected,
        configured_explicitly=configured,
        allows_contingency_fallback=not configured,
    )


def validate_emotion_pipeline(pipeline: Any, *, selected: str) -> None:
    """Garante contrato EmotionPipeline + 7 classes; checa dim. do baseline-tfidf."""
    if not isinstance(pipeline, EmotionPipeline):
        raise TypeError(
            f"Artefato emocional incompatível para '{selected}': "
            f"esperado EmotionPipeline, obtido {type(pipeline).__name__}."
        )
    labels = list(getattr(pipeline, "labels", []) or [])
    if labels != list(EKMAN_LABELS):
        raise ValueError(
            f"Ordem/conjunto de rótulos incompatível para '{selected}': {labels!r}. "
            f"Esperado: {list(EKMAN_LABELS)}."
        )
    thresholds = getattr(pipeline, "thresholds_", None)
    if thresholds is None or len(thresholds) != len(EKMAN_LABELS):
        raise ValueError(
            f"Thresholds emocionais ausentes ou incompletos para '{selected}'."
        )
    n_features = int(getattr(pipeline, "n_features", 0) or 0)
    if selected == "baseline-tfidf" and n_features != BASELINE_TFIDF_N_FEATURES:
        raise ValueError(
            f"Dimensionalidade incompatível para '{selected}': "
            f"n_features={n_features}, esperado {BASELINE_TFIDF_N_FEATURES}."
        )


def validate_emotion_artifacts(paths: EmotionArtifactPaths) -> Path:
    """Exige joblib quando o perfil/dir foi escolhido explicitamente."""
    if not paths.model_path.is_file():
        raise FileNotFoundError(
            f"Artefato emocional ausente para '{paths.selected}': {EMOTION_JOBLIB_NAME}. "
            "Verifique EMOTION_MODEL_DIR / EMOTION_MODEL_PROFILE. "
            "Não há fallback silencioso para a contingência de 14 frases."
        )
    return paths.model_path
