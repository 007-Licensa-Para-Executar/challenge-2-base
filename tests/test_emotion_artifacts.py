"""Testes da seleção configurável Emotion-v2 (default vs baseline_tfidf)."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pytest

from models.emotion_artifacts import (
    BASELINE_TFIDF_N_FEATURES,
    resolve_emotion_artifact_paths,
    validate_emotion_artifacts,
    validate_emotion_pipeline,
)
from models.emotion_net import EKMAN_LABELS, EmotionPipeline
from models.emotion_predictor import EmotionDiaryPredictor


def test_default_allows_contingency(tmp_path: Path):
    (tmp_path / "dist").mkdir()
    paths = resolve_emotion_artifact_paths(root=tmp_path, env={})
    assert paths.selected == "default"
    assert paths.configured_explicitly is False
    assert paths.allows_contingency_fallback is True
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=True,
        model_profile=paths.selected,
    )
    assert pred.model_source == "contingency"
    out = pred.predict("Separei os cabos e limpei a gaveta.")
    assert out.model_source == "contingency"
    assert out.model_profile == "default"


def test_baseline_tfidf_profile_no_silent_fallback(tmp_path: Path):
    dist = tmp_path / "dist"
    v2 = dist / "emotion-v2" / "baseline_tfidf"
    dist.mkdir()
    v2.mkdir(parents=True)
    # joblib legado em dist/ — não deve ser usado quando o perfil experimental falta
    (dist / "emotion_classifier.joblib").write_bytes(b"not-a-pipeline")
    paths = resolve_emotion_artifact_paths(
        root=tmp_path, env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"}
    )
    assert paths.selected == "baseline-tfidf"
    assert paths.configured_explicitly is True
    assert paths.allows_contingency_fallback is False
    with pytest.raises(FileNotFoundError, match="Não há fallback silencioso"):
        validate_emotion_artifacts(paths)
    with pytest.raises((FileNotFoundError, RuntimeError)):
        EmotionDiaryPredictor(
            model_path=paths.model_path,
            allow_contingency_fallback=False,
            model_profile=paths.selected,
            validate_pipeline=True,
        )


def test_invalid_emotion_profile():
    with pytest.raises(ValueError, match="EMOTION_MODEL_PROFILE"):
        resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "sbert"})


def test_incompatible_pipeline_rejected(tmp_path: Path):
    v2 = tmp_path / "dist" / "emotion-v2" / "baseline_tfidf"
    v2.mkdir(parents=True)
    bad = EmotionPipeline(n_features=200, hidden_units=[16], random_state=0)
    # labels erradas
    bad.labels = ["a", "b", "c", "d", "e", "f", "g"]
    joblib.dump(bad, v2 / "emotion_classifier.joblib")
    paths = resolve_emotion_artifact_paths(
        root=tmp_path, env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"}
    )
    with pytest.raises((TypeError, ValueError, RuntimeError)):
        EmotionDiaryPredictor(
            model_path=paths.model_path,
            allow_contingency_fallback=False,
            model_profile=paths.selected,
            validate_pipeline=True,
        )


def test_validate_pipeline_requires_5000_for_baseline():
    pipe = EmotionPipeline(n_features=200, hidden_units=[8], random_state=0)
    pipe.labels = list(EKMAN_LABELS)
    pipe.thresholds_ = np.full(7, 0.5)
    with pytest.raises(ValueError, match="Dimensionalidade"):
        validate_emotion_pipeline(pipe, selected="baseline-tfidf")


def test_real_baseline_tfidf_loads_when_present():
    root = Path(__file__).resolve().parents[1]
    artifact = root / "dist/emotion-v2/baseline_tfidf/emotion_classifier.joblib"
    if not artifact.is_file():
        pytest.skip("baseline TF-IDF ausente nesta worktree")
    paths = resolve_emotion_artifact_paths(
        root=root, env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"}
    )
    validate_emotion_artifacts(paths)
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
    )
    assert pred.model_source == "baseline_tfidf"
    assert pred.pipeline is not None
    assert list(pred.pipeline.labels) == list(EKMAN_LABELS)
    assert pred.pipeline.n_features == BASELINE_TFIDF_N_FEATURES
    assert len(pred.pipeline.thresholds_) == 7
    out = pred.predict("Recebi uma notícia maravilhosa e fiquei muito feliz.")
    assert out.model_source == "baseline_tfidf"
    assert out.model_profile == "baseline-tfidf"
    assert out.primary_emotion
    assert set(out.probabilities) == set(EKMAN_LABELS)


def test_dashboard_cli_emotion_status_and_predict(monkeypatch):
    import agents.extractor.dashboard_cli as cli

    root = Path(__file__).resolve().parents[1]
    artifact = root / "dist/emotion-v2/baseline_tfidf/emotion_classifier.joblib"
    if not artifact.is_file():
        pytest.skip("baseline TF-IDF ausente")

    monkeypatch.setenv("EMOTION_MODEL_PROFILE", "baseline_tfidf")
    cli._reset_emotion_predictor_cache()
    status = cli._dispatch("emotion-status", {})
    assert status["emotion"]["selected"] == "baseline-tfidf"
    assert status["emotion"]["ready"] is True
    assert status["emotion"]["compatible"] is True

    pred = cli._dispatch(
        "emotion", {"text": "Hoje organizei meus arquivos e arrumei minha mesa."}
    )
    assert pred["model_source"] == "baseline_tfidf"
    assert pred["model_profile"] == "baseline-tfidf"
    assert "raw_primary_emotion" in pred
    assert pred["emotion_provenance"]["schema_version"] == 1
    assert pred["emotion_provenance"]["raw"]["emotion"] == pred["raw_primary_emotion"]
    assert pred["emotion_provenance"]["heuristics"]["applied"] is False

    monkeypatch.delenv("EMOTION_MODEL_PROFILE", raising=False)
    cli._reset_emotion_predictor_cache()


def test_theme_profile_untouched_by_emotion_env(monkeypatch, tmp_path: Path):
    from models.theme_artifacts import resolve_theme_artifact_paths

    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "best_theme_mlp.pt").write_bytes(b"x")
    (tmp_path / "dist" / "theme_embedder.joblib").write_bytes(b"y")
    monkeypatch.setenv("EMOTION_MODEL_PROFILE", "baseline_tfidf")
    theme = resolve_theme_artifact_paths(root=tmp_path, env={"THEME_MODEL_PROFILE": "v1"})
    assert theme.selected == "v1"
    emotion = resolve_emotion_artifact_paths(
        root=tmp_path, env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"}
    )
    assert emotion.selected == "baseline-tfidf"


def test_hybrid_polarity_still_independent_of_emotion_model():
    from agents.extractor.dashboard_cli import _compute_hybrid_polarity

    text = "Hoje organizei meus arquivos e arrumei minha mesa."
    hybrid, _ = _compute_hybrid_polarity(text, primary_emotion="tristeza", textual_risk=False)
    assert abs(hybrid) < 0.35
