"""Characterization tests: freeze current R1/R3/R4/R7 behavior including known errors.

These tests document the live heuristic engine. They intentionally assert
current (sometimes undesirable) outcomes so a future controlled revision
cannot silently drift. Do not "fix" the rules to satisfy these cases —
change the tests only when rules are deliberately revised.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import (
    RULE_DISGUST,
    RULE_GRIEF,
    RULE_HOSTILITY,
    RULE_NEGATIVE_POLARITY_VETO,
    EmotionDiaryPredictor,
)

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "evaluation" / "emotion_heuristic_audit_v1.json"
FREEZE = ROOT / "evaluation" / "emotion_heuristic_rules_freeze_v1.json"


@pytest.fixture(scope="module")
def predictor() -> EmotionDiaryPredictor:
    """Freeze baseline uses original R1/R3/R4 (flags off), independent of ambient env."""
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    return EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        heuristic_profile="",  # flag-only mode; ignore ambient EMOTION_HEURISTIC_PROFILE
        r1_revision="original",
        r3_revision="original",
        r4_revision="original",
    )


def test_freeze_manifest_matches_code_constants():
    freeze = json.loads(FREEZE.read_text(encoding="utf-8"))
    assert freeze["priority_order"][0] == "R1_hostility"
    assert freeze["priority_order"][2] == "R3_grief"
    assert freeze["priority_order"][3] == "R4_disgust"
    assert freeze["priority_order"][-1] == "R7_negative_polarity_veto"
    assert "raiva" in freeze["rules"]["R1_hostility"]["triggers"]
    assert "perdi" in freeze["rules"]["R3_grief"]["triggers"]
    assert "desconforto" in freeze["rules"]["R4_disgust"]["triggers"]


def test_audit_set_is_independent_and_fictional():
    payload = json.loads(AUDIT.read_text(encoding="utf-8"))
    assert payload["name"] == "emotion_heuristic_audit_v1"
    assert len(payload["cases"]) >= 40
    ids = [c["id"] for c in payload["cases"]]
    assert len(ids) == len(set(ids))
    # Must not reuse holdout items as development cases (exact text match).
    holdout_items = json.loads((ROOT / "evaluation" / "emotion_holdout_v2.json").read_text(encoding="utf-8"))
    holdout_texts = {
        str(item.get("text") or "").strip()
        for item in holdout_items
        if isinstance(item, dict)
    }
    for case in payload["cases"]:
        assert case["text"].strip() not in holdout_texts


def test_r1_substring_false_positive_motors(predictor: EmotionDiaryPredictor):
    out = predictor.predict("O técnico mediu a raiva dos motores antes de ajustar o torque.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.ekman_emotion == "raiva"
    assert out.heuristics_applied is True
    assert any(t["trigger"] == "raiva" for t in out.triggers_matched)


def test_r1_confidence_floor_without_label_change(predictor: EmotionDiaryPredictor):
    out = predictor.predict("Fiquei com muita raiva depois de uma discussão injusta.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.ekman_emotion == "raiva"
    assert out.label_changed is False
    assert out.confidence_changed is True
    assert out.confidence == pytest.approx(0.88)
    assert out.raw_confidence < 0.88 or out.raw_confidence == pytest.approx(0.855, abs=0.05)


def test_r3_perdi_emprego_false_positive(predictor: EmotionDiaryPredictor):
    out = predictor.predict("Perdi o emprego ontem e ainda não sei como pagar o aluguel.")
    assert out.rule_id == RULE_GRIEF
    assert out.ekman_emotion == "tristeza"
    assert any(t["trigger"] == "perdi" for t in out.triggers_matched)


def test_r3_luto_true_positive(predictor: EmotionDiaryPredictor):
    out = predictor.predict("Estou em luto e ainda choro quando lembro dela.")
    assert out.rule_id == RULE_GRIEF
    assert out.ekman_emotion == "tristeza"


def test_r4_desconforto_fisico_false_positive(predictor: EmotionDiaryPredictor):
    out = predictor.predict("Senti desconforto na nuca depois de dormir torto no sofá.")
    assert out.rule_id == RULE_DISGUST
    assert out.ekman_emotion == "nojo"
    assert any(t["trigger"] == "desconforto" for t in out.triggers_matched)


def test_r4_repulsa_true_positive(predictor: EmotionDiaryPredictor):
    out = predictor.predict("Senti muita repulsa ao encontrar comida estragada.")
    assert out.rule_id == RULE_DISGUST
    assert out.ekman_emotion == "nojo"
    assert out.raw_primary_emotion != "nojo" or out.label_changed is False


def test_r7_preocupacao_profissional(predictor: EmotionDiaryPredictor):
    # Exact demo string that currently yields alegria→tristeza via R7.
    out = predictor.predict(
        "Estou preocupado com as cobranças no trabalho e minhas metas."
    )
    assert out.rule_id == RULE_NEGATIVE_POLARITY_VETO
    assert out.raw_primary_emotion in {"alegria", "surpresa", "neutro"}
    assert out.ekman_emotion in {"tristeza", "medo", "raiva", "nojo"}
    assert out.polarity_score_used is not None
    assert out.polarity_score_used <= -0.15
    assert out.triggers_matched == []


def test_r7_does_not_invent_triggers(predictor: EmotionDiaryPredictor):
    out = predictor.predict(
        "Estou preocupado com as cobranças no trabalho e minhas metas."
    )
    assert out.emotion_provenance["heuristics"]["triggers_matched"] == []


def test_negation_raiva_still_fires_r1_today(predictor: EmotionDiaryPredictor):
    """Known defect freeze: negation is not handled."""
    out = predictor.predict("Não estou com raiva; apenas descrevo o que aconteceu ontem.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.ekman_emotion == "raiva"
