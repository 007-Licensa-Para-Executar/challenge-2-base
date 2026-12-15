"""Development regression tests for experimental R1 revision (EMOTION_R1_REVISION).

Separated from independent R3/R4 eval sets and the frozen 49-case audit.
"""

from __future__ import annotations

import numpy as np
import pytest

from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_DISGUST,
    RULE_GRIEF,
    RULE_HOSTILITY,
    RULE_HOSTILITY_VARIANT_REVISED,
    EmotionDiaryPredictor,
    match_hostility_triggers_revised,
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


@pytest.fixture
def revised() -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r1_revision="revised",
        r3_revision="original",
        r4_revision="original",
    )


@pytest.fixture
def original() -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r1_revision="original",
        r3_revision="original",
        r4_revision="original",
    )


def test_resolve_r1_defaults_original(monkeypatch):
    monkeypatch.delenv("EMOTION_R1_REVISION", raising=False)
    assert resolve_r1_revision() == "original"
    assert resolve_r1_revision("revised") == "revised"


def test_original_still_fires_technical_raiva(original: EmotionDiaryPredictor):
    out = original.predict("O técnico mediu a raiva dos motores antes de ajustar o torque.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_preserves_explicit_furioso(revised: EmotionDiaryPredictor):
    out = revised.predict("Estou furioso com o tratamento grosseiro que recebi na reunião.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.ekman_emotion == "raiva"
    assert out.emotion_provenance["heuristics"]["rule_variant"] == RULE_HOSTILITY_VARIANT_REVISED


def test_revised_preserves_raiva_intensa(revised: EmotionDiaryPredictor):
    out = revised.predict("Senti uma raiva intensa quando me interromperam de forma humilhante.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_preserves_quebrar_tudo(revised: EmotionDiaryPredictor):
    out = revised.predict("Tive vontade de quebrar tudo depois da discussão injusta.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_preserves_absurdo_with_desprezo(revised: EmotionDiaryPredictor):
    out = revised.predict("Saí da sala decidido a nunca mais engolir aquele desprezo absurdo.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_catches_humilhar_without_raiva(revised: EmotionDiaryPredictor):
    out = revised.predict("Queria gritar com o gestor por me humilhar na frente da equipe.")
    assert out.rule_id == RULE_HOSTILITY
    assert any(t["trigger"] in {"humilhar", "gritar com"} for t in out.triggers_matched)


def test_revised_skips_technical_raiva(revised: EmotionDiaryPredictor):
    out = revised.predict("O técnico mediu a raiva dos motores antes de ajustar o torque.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_residual_curve(revised: EmotionDiaryPredictor):
    out = revised.predict("O relatório cita a curva de raiva residual do equipamento hidráulico.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_negation_raiva(revised: EmotionDiaryPredictor):
    out = revised.predict("Não estou com raiva; apenas descrevo o que aconteceu ontem.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_negation_irritado(revised: EmotionDiaryPredictor):
    out = revised.predict("Não estou irritado; só cansado de repetir a mesma explicação.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_third_party_citation(revised: EmotionDiaryPredictor):
    out = revised.predict("Minha colega disse que sentiu raiva, mas eu só escutei em silêncio.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_filme_citation(revised: EmotionDiaryPredictor):
    out = revised.predict("No filme o personagem gritava de raiva, e eu comentei a cena com calma.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_absurdo_preco_cafe(revised: EmotionDiaryPredictor):
    out = revised.predict("Achei absurdo o preço do café, mas continuei o dia normalmente.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_skips_mere_disagreement(revised: EmotionDiaryPredictor):
    out = revised.predict("Discordo da proposta, mas não estou com raiva nem irritado.")
    assert out.rule_id != RULE_HOSTILITY


def test_revised_confidence_floor_when_already_raiva():
    pred = EmotionDiaryPredictor(
        pipeline=_StubPipeline(primary="raiva", confidence=0.70),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r1_revision="revised",
        r3_revision="original",
        r4_revision="original",
    )
    out = pred.predict("Senti uma raiva intensa depois da discussão injusta.")
    assert out.rule_id == RULE_HOSTILITY
    assert out.label_changed is False
    assert out.confidence == pytest.approx(0.88)
    assert out.confidence_changed is True


def test_revised_does_not_alter_r3_original(revised: EmotionDiaryPredictor):
    out = revised.predict("Estou em luto e ainda choro quando lembro dela.")
    assert out.rule_id == RULE_GRIEF
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_revised_does_not_alter_r4_original(revised: EmotionDiaryPredictor):
    out = revised.predict("Senti muita repulsa ao encontrar comida estragada.")
    assert out.rule_id == RULE_DISGUST
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_matcher_word_boundary_avoids_substring_inside_token():
    assert match_hostility_triggers_revised("o diagnostico foi revisado ontem.") == []
