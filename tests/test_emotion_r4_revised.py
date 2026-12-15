"""Development regression tests for experimental R4 revision (EMOTION_R4_REVISION).

Separated from the frozen 49-case audit battery. Does not replace
test_emotion_heuristic_audit_freeze.py, which continues to characterize original R4.
"""

from __future__ import annotations

import pytest

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_DISGUST,
    RULE_DISGUST_VARIANT_REVISED,
    RULE_HOSTILITY,
    EmotionDiaryPredictor,
    match_disgust_triggers_revised,
    resolve_r4_revision,
)
import numpy as np


class _StubPipeline:
    def __init__(self, primary: str = "neutro", confidence: float = 0.4):
        self._primary = primary
        self._confidence = confidence
        self._probs = {lbl: 0.05 for lbl in EKMAN_LABELS}
        self._probs[primary] = max(confidence, 0.5)
        self.thresholds_ = np.array([0.5] * len(EKMAN_LABELS), dtype=float)
        self.n_features = 384

    def predict_primary_emotion(self, text: str) -> dict:
        return {
            "primary_emotion": self._primary,
            "confidence": self._confidence,
            "relative_score": self._confidence / 0.5,
            "detected_emotions": [self._primary],
            "probabilities": dict(self._probs),
            "thresholds": {lbl: 0.5 for lbl in EKMAN_LABELS},
        }


@pytest.fixture
def revised_stub() -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r4_revision="revised",
    )


@pytest.fixture
def original_stub() -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r4_revision="original",
    )


def test_resolve_r4_revision_defaults_original(monkeypatch):
    monkeypatch.delenv("EMOTION_R4_REVISION", raising=False)
    assert resolve_r4_revision() == "original"
    assert resolve_r4_revision("") == "original"
    assert resolve_r4_revision("revised") == "revised"
    monkeypatch.setenv("EMOTION_R4_REVISION", "experimental")
    assert resolve_r4_revision() == "revised"


def test_original_r4_still_fires_on_desconforto(original_stub: EmotionDiaryPredictor):
    out = original_stub.predict("Senti desconforto na nuca depois de dormir torto no sofá.")
    assert out.rule_id == RULE_DISGUST
    assert out.ekman_emotion == "nojo"
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_revised_r4_skips_desconforto_fisico(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Senti desconforto na nuca depois de dormir torto no sofá.")
    assert out.rule_id != RULE_DISGUST
    assert out.ekman_emotion != "nojo" or out.heuristics_applied is False


def test_revised_r4_skips_medication_nausea(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Tive náusea forte após o remédio novo.")
    assert out.rule_id != RULE_DISGUST


def test_revised_r4_skips_domestic_sujeira(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Limpei a sujeira do chão da cozinha após o almoço.")
    assert out.rule_id != RULE_DISGUST


def test_revised_r4_skips_negated_repulsa(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Não senti repulsa; apenas estranhei o cheiro do produto.")
    assert out.rule_id != RULE_DISGUST
    assert match_disgust_triggers_revised(
        "nao senti repulsa; apenas estranhei o cheiro do produto."
    ) == []


def test_revised_r4_preserves_explicit_repulsa(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Senti muita repulsa ao encontrar comida estragada.")
    assert out.rule_id == RULE_DISGUST
    assert out.ekman_emotion == "nojo"
    assert out.emotion_provenance["heuristics"]["rule_variant"] == RULE_DISGUST_VARIANT_REVISED
    assert any(t["trigger"] == "repulsa" for t in out.triggers_matched)
    assert out.triggers_matched[0]["basis"] == "normalized_word_boundary"


def test_revised_r4_preserves_asco_and_desprezo(revised_stub: EmotionDiaryPredictor):
    asco = revised_stub.predict("Sinto asco da mentira repetida naquele ambiente de trabalho.")
    desprezo = revised_stub.predict(
        "Olhei com desprezo para a proposta desonesta que me fizeram."
    )
    assert asco.rule_id == RULE_DISGUST
    assert desprezo.rule_id == RULE_DISGUST


def test_revised_r4_does_not_alter_r1(revised_stub: EmotionDiaryPredictor):
    out = revised_stub.predict("Fiquei com muita raiva depois de uma discussão injusta.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.ekman_emotion == "raiva"
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_revised_r4_word_boundary_avoids_substring_inside_token():
    # "asco" must not fire inside a longer alphanumeric token.
    hits = match_disgust_triggers_revised("o diagnostico foi revisado ontem.")
    assert hits == []


def test_flag_independent_of_emotion_model_profile(monkeypatch):
    monkeypatch.delenv("EMOTION_HEURISTIC_PROFILE", raising=False)
    monkeypatch.setenv("EMOTION_R4_REVISION", "revised")
    monkeypatch.setenv("EMOTION_MODEL_PROFILE", "baseline_tfidf")
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        heuristic_profile="",
    )
    assert pred.r4_revision == "revised"
    assert pred.model_profile in {"baseline-tfidf", "baseline_tfidf", paths.selected}
    out = pred.predict("Não tenho repulsa desse cheiro; só estou descrevendo o ambiente.")
    assert out.rule_id != RULE_DISGUST
