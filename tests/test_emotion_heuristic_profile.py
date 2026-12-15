"""Tests for EMOTION_HEURISTIC_PROFILE joint experimental config."""

from __future__ import annotations

import numpy as np
import pytest

from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_DISGUST,
    RULE_DISGUST_VARIANT_REVISED,
    RULE_GRIEF,
    RULE_GRIEF_VARIANT_REVISED,
    RULE_HOSTILITY,
    RULE_HOSTILITY_VARIANT_REVISED,
    EmotionDiaryPredictor,
    build_emotion_provenance,
    resolve_heuristic_revisions,
    resolve_r1_revision,
)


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


def _pred(**kwargs) -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        **kwargs,
    )


def test_default_without_profile_uses_individual_flags(monkeypatch):
    monkeypatch.delenv("EMOTION_HEURISTIC_PROFILE", raising=False)
    monkeypatch.delenv("EMOTION_R1_REVISION", raising=False)
    monkeypatch.delenv("EMOTION_R3_REVISION", raising=False)
    monkeypatch.delenv("EMOTION_R4_REVISION", raising=False)
    cfg = resolve_heuristic_revisions(env={})
    assert cfg.profile == "default"
    assert cfg.r1 == cfg.r3 == cfg.r4 == "original"
    pred = _pred(heuristic_profile="")
    assert pred.heuristic_profile == "default"
    assert pred.r1_revision == "original"


def test_profile_original_forces_all_original(monkeypatch):
    monkeypatch.delenv("EMOTION_R1_REVISION", raising=False)
    monkeypatch.delenv("EMOTION_R3_REVISION", raising=False)
    monkeypatch.delenv("EMOTION_R4_REVISION", raising=False)
    cfg = resolve_heuristic_revisions(heuristic_profile="original", env={})
    assert cfg.profile == "original"
    assert cfg.r1 == cfg.r3 == cfg.r4 == "original"
    pred = _pred(heuristic_profile="original")
    assert pred.r1_revision == "original"
    assert pred.r3_revision == "original"
    assert pred.r4_revision == "original"


def test_profile_revised_r134_forces_all_revised():
    cfg = resolve_heuristic_revisions(heuristic_profile="revised_r134", env={})
    assert cfg.profile == "revised_r134"
    assert cfg.r1 == cfg.r3 == cfg.r4 == "revised"
    pred = _pred(heuristic_profile="revised_r134")
    assert pred.heuristic_profile == "revised_r134"
    assert pred.r1_revision == pred.r3_revision == pred.r4_revision == "revised"
    # R5 remains opt-in via EMOTION_R5_REVISION only.
    assert pred.r5_revision == "original"


def test_individual_flags_still_work_without_profile(monkeypatch):
    monkeypatch.delenv("EMOTION_HEURISTIC_PROFILE", raising=False)
    cfg = resolve_heuristic_revisions(
        env={"EMOTION_R4_REVISION": "revised", "EMOTION_R1_REVISION": "", "EMOTION_R3_REVISION": ""}
    )
    assert cfg.profile == "default"
    assert cfg.r4 == "revised"
    assert cfg.r1 == "original"
    assert resolve_r1_revision("") == "original"


def test_conflict_profile_vs_individual_flag():
    with pytest.raises(ValueError, match="Conflito heurístico"):
        resolve_heuristic_revisions(
            heuristic_profile="revised_r134",
            env={"EMOTION_R1_REVISION": "original"},
        )
    with pytest.raises(ValueError, match="Conflito heurístico"):
        resolve_heuristic_revisions(
            heuristic_profile="original",
            r4_revision="revised",
            env={},
        )


def test_consistent_redundant_flags_ok():
    cfg = resolve_heuristic_revisions(
        heuristic_profile="revised_r134",
        env={
            "EMOTION_R1_REVISION": "revised",
            "EMOTION_R3_REVISION": "revised",
            "EMOTION_R4_REVISION": "revised",
        },
    )
    assert cfg.r1 == "revised"


def test_unknown_profile_errors():
    with pytest.raises(ValueError, match="desconhecido"):
        resolve_heuristic_revisions(heuristic_profile="sbert_magic", env={})


def test_provenance_includes_profile_and_revisions():
    payload = build_emotion_provenance(
        model_source="baseline_tfidf",
        model_profile="baseline-tfidf",
        raw_emotion="neutro",
        raw_confidence=0.4,
        final_emotion="raiva",
        final_confidence=0.88,
        heuristics_applied=True,
        label_changed=True,
        confidence_changed=True,
        rule_id=RULE_HOSTILITY,
        triggers_matched=[],
        polarity_score_used=None,
        sub_emotion_id=None,
        sub_emotion_source="default_primary",
        rule_variant=RULE_HOSTILITY_VARIANT_REVISED,
        heuristic_profile="revised_r134",
        heuristic_revisions={"r1": "revised", "r3": "revised", "r4": "revised"},
    )
    assert payload["schema_version"] == 1
    assert payload["heuristic_profile"] == "revised_r134"
    assert payload["heuristic_revisions"]["r1"] == "revised"


def test_predictor_provenance_with_joint_profile():
    pred = _pred(heuristic_profile="revised_r134")
    out = pred.predict("Estou furioso com o tratamento grosseiro que recebi na reunião.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.emotion_provenance["heuristic_profile"] == "revised_r134"
    assert out.emotion_provenance["heuristic_revisions"]["r3"] == "revised"
    assert out.emotion_provenance["heuristics"]["rule_variant"] == RULE_HOSTILITY_VARIANT_REVISED


def test_revised_r134_activates_r3_and_r4_variants():
    pred = _pred(heuristic_profile="revised_r134")
    grief = pred.predict("Estou em luto e ainda choro quando lembro dela.")
    assert grief.rule_id == RULE_GRIEF
    assert grief.emotion_provenance["heuristics"]["rule_variant"] == RULE_GRIEF_VARIANT_REVISED
    disgust = pred.predict("Senti muita repulsa ao encontrar comida estragada.")
    assert disgust.rule_id == RULE_DISGUST
    assert disgust.emotion_provenance["heuristics"]["rule_variant"] == RULE_DISGUST_VARIANT_REVISED


def test_priority_order_unchanged_under_profile():
    """R1 still wins over R3/R4 when all revised."""
    pred = _pred(heuristic_profile="revised_r134")
    out = pred.predict(
        "Estou em luto pelo meu pai, furioso com o hospital e com asco da hipocrisia."
    )
    assert out.rule_id == RULE_HOSTILITY


def test_legacy_provenance_without_profile_fields():
    payload = build_emotion_provenance(
        model_source="baseline_tfidf",
        model_profile="baseline-tfidf",
        raw_emotion="neutro",
        raw_confidence=0.4,
        final_emotion="neutro",
        final_confidence=0.4,
        heuristics_applied=False,
        label_changed=False,
        confidence_changed=False,
        rule_id=None,
        triggers_matched=[],
        polarity_score_used=None,
        sub_emotion_id=None,
        sub_emotion_source="default_primary",
    )
    # When not passed, fields omitted — older readers unaffected.
    assert "heuristic_profile" not in payload
    assert "heuristic_revisions" not in payload
