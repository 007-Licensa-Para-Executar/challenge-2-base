"""Rastreabilidade emocional: instrumentação R1–R7 sem alterar decisões das regras."""

from __future__ import annotations

import numpy as np
import pytest

from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_ASSESSMENT_ANXIETY,
    RULE_DEJECTION,
    RULE_DISGUST,
    RULE_GRIEF,
    RULE_HOSTILITY,
    RULE_NEGATIVE_POLARITY_VETO,
    RULE_POSITIVE_POLARITY_VETO,
    EmotionDiaryPredictor,
    build_emotion_provenance,
)
from models.emotion_taxonomy import resolve_sub_emotion_with_source


class _StubPipeline:
    """Pipeline controlado: decisões de rede fixas; regras reais do predictor."""

    def __init__(self, primary: str, confidence: float, probabilities: dict[str, float] | None = None):
        self._primary = primary
        self._confidence = confidence
        base = {lbl: 0.05 for lbl in EKMAN_LABELS}
        if probabilities:
            base.update(probabilities)
        else:
            base[primary] = max(confidence, 0.5)
        self._probs = base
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


def _predictor(primary: str, confidence: float, probs: dict[str, float] | None = None) -> EmotionDiaryPredictor:
    return EmotionDiaryPredictor(
        pipeline=_StubPipeline(primary, confidence, probs),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
    )


def test_build_emotion_provenance_schema():
    payload = build_emotion_provenance(
        model_source="baseline_tfidf",
        model_profile="baseline-tfidf",
        raw_emotion="alegria",
        raw_confidence=0.45,
        final_emotion="tristeza",
        final_confidence=0.35,
        heuristics_applied=True,
        label_changed=True,
        confidence_changed=True,
        rule_id=RULE_NEGATIVE_POLARITY_VETO,
        triggers_matched=[],
        polarity_score_used=-0.42,
        sub_emotion_id="desanimo",
        sub_emotion_source="keyword_match",
    )
    assert payload["schema_version"] == 1
    assert "probabilities" not in payload
    assert payload["heuristics"]["rule_id"] == RULE_NEGATIVE_POLARITY_VETO
    assert "rule_variant" not in payload["heuristics"]


def test_build_emotion_provenance_optional_rule_variant():
    payload = build_emotion_provenance(
        model_source="baseline_tfidf",
        model_profile="baseline-tfidf",
        raw_emotion="neutro",
        raw_confidence=0.4,
        final_emotion="nojo",
        final_confidence=0.85,
        heuristics_applied=True,
        label_changed=True,
        confidence_changed=True,
        rule_id=RULE_DISGUST,
        triggers_matched=[
            {"trigger": "repulsa", "start": 6, "end": 13, "basis": "normalized_word_boundary"}
        ],
        polarity_score_used=None,
        sub_emotion_id=None,
        sub_emotion_source="default_primary",
        rule_variant="r4_v1_revised",
    )
    assert payload["schema_version"] == 1
    assert payload["heuristics"]["rule_variant"] == "r4_v1_revised"
    assert payload["heuristics"]["triggers_matched"][0]["trigger"] == "repulsa"


def test_build_emotion_provenance_optional_r3_rule_variant():
    payload = build_emotion_provenance(
        model_source="baseline_tfidf",
        model_profile="baseline-tfidf",
        raw_emotion="neutro",
        raw_confidence=0.4,
        final_emotion="tristeza",
        final_confidence=0.90,
        heuristics_applied=True,
        label_changed=True,
        confidence_changed=True,
        rule_id=RULE_GRIEF,
        triggers_matched=[
            {"trigger": "luto", "start": 9, "end": 13, "basis": "normalized_word_boundary"}
        ],
        polarity_score_used=None,
        sub_emotion_id=None,
        sub_emotion_source="default_primary",
        rule_variant="r3_v1_revised",
    )
    assert payload["heuristics"]["rule_variant"] == "r3_v1_revised"
    assert payload["heuristics"]["rule_id"] == RULE_GRIEF


def test_build_emotion_provenance_optional_r1_rule_variant():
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
        triggers_matched=[
            {"trigger": "furioso", "start": 6, "end": 13, "basis": "normalized_word_boundary"}
        ],
        polarity_score_used=None,
        sub_emotion_id=None,
        sub_emotion_source="default_primary",
        rule_variant="r1_v1_revised",
    )
    assert payload["schema_version"] == 1
    assert payload["heuristics"]["rule_variant"] == "r1_v1_revised"
    assert payload["heuristics"]["rule_id"] == RULE_HOSTILITY
    assert payload["heuristics"]["triggers_matched"][0]["trigger"] == "furioso"


def test_r1_hostility_label_and_confidence():
    pred = _predictor("neutro", 0.4)
    out = pred.predict("Fiquei com muita raiva dessa injustiça.")
    assert out.ekman_emotion == "raiva"
    assert out.rule_id == RULE_HOSTILITY
    assert out.heuristics_applied is True
    assert out.label_changed is True
    assert out.confidence_changed is True
    assert out.raw_primary_emotion == "neutro"
    assert out.raw_confidence == pytest.approx(0.4)
    assert out.confidence == pytest.approx(0.88)
    assert any(t["trigger"] == "raiva" for t in out.triggers_matched)
    assert out.emotion_provenance["heuristics"]["applied"] is True


def test_r1_confidence_only_same_label():
    """Regra aplicada sem mudança de rótulo (só piso de confiança)."""
    pred = _predictor("raiva", 0.7)
    out = pred.predict("Senti raiva depois da discussão.")
    assert out.ekman_emotion == "raiva"
    assert out.rule_id == RULE_HOSTILITY
    assert out.heuristics_applied is True
    assert out.label_changed is False
    assert out.confidence_changed is True
    assert out.confidence == pytest.approx(0.88)
    assert out.raw_confidence == pytest.approx(0.7)


def test_r2_positive_polarity_veto():
    pred = _predictor("tristeza", 0.5)
    out = pred.predict("Estou muito feliz e grato apesar de tudo.")
    assert out.ekman_emotion == "alegria"
    assert out.rule_id == RULE_POSITIVE_POLARITY_VETO
    assert out.heuristics_applied is True
    assert out.label_changed is True
    assert out.polarity_score_used is not None
    assert out.polarity_score_used >= 0.15
    assert out.triggers_matched == []


def test_r3_grief():
    pred = _predictor("neutro", 0.4)
    out = pred.predict("Estou em luto desde que perdi alguém querido.")
    assert out.ekman_emotion == "tristeza"
    assert out.rule_id == RULE_GRIEF
    assert any(t["trigger"] in {"luto", "perdi"} for t in out.triggers_matched)
    assert all("start" in t and "end" in t for t in out.triggers_matched)


def test_r4_disgust():
    pred = _predictor("tristeza", 0.3)
    out = pred.predict("Senti muita repulsa ao ver aquilo.")
    assert out.ekman_emotion == "nojo"
    assert out.primary_emotion == "nojinho"
    assert out.rule_id == RULE_DISGUST
    assert any(t["trigger"] == "repulsa" for t in out.triggers_matched)
    assert out.confidence == pytest.approx(0.85)


def test_r5_assessment_anxiety():
    pred = _predictor("alegria", 0.4)
    out = pred.predict("Estou ansioso com a prova de amanhã.")
    assert out.ekman_emotion == "medo"
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY
    assert any(t["trigger"] in {"prova", "ansioso"} for t in out.triggers_matched)


def test_r6_dejection():
    pred = _predictor("neutro", 0.4)
    out = pred.predict("Que dia péssimo, estou desanimado e sem forças.")
    assert out.ekman_emotion == "tristeza"
    assert out.rule_id == RULE_DEJECTION
    assert out.heuristics_applied is True


def test_r7_negative_polarity_veto():
    probs = {lbl: 0.1 for lbl in EKMAN_LABELS}
    probs["alegria"] = 0.45
    probs["tristeza"] = 0.35
    probs["medo"] = 0.2
    pred = _predictor("alegria", 0.45, probs)
    out = pred.predict("Estou preocupado com as cobranças no trabalho e minhas metas.")
    assert out.rule_id == RULE_NEGATIVE_POLARITY_VETO
    assert out.raw_primary_emotion == "alegria"
    assert out.ekman_emotion in {"tristeza", "medo", "raiva", "nojo"}
    assert out.label_changed is True
    assert out.polarity_score_used is not None
    assert out.polarity_score_used <= -0.15
    # Confiança final vem da probabilidade da rede no candidato, não do piso heurístico.
    assert out.confidence == pytest.approx(out.probabilities[out.ekman_emotion])


def test_no_heuristic_neutral_text():
    pred = _predictor("neutro", 0.54)
    out = pred.predict("Hoje organizei meus arquivos e arrumei minha mesa.")
    assert out.ekman_emotion == "neutro"
    assert out.heuristics_applied is False
    assert out.rule_id is None
    assert out.label_changed is False
    assert out.confidence_changed is False
    assert out.emotion_provenance["heuristics"]["applied"] is False


def test_negation_does_not_invent_triggers():
    pred = _predictor("tristeza", 0.99)
    out = pred.predict("Não estou triste; só relatando o fato.")
    # Sem mudança de regra obrigatória: conf alta bloqueia R2.
    assert out.raw_primary_emotion == "tristeza"
    assert out.ekman_emotion == "tristeza"
    assert out.rule_id is None
    assert out.triggers_matched == []


def test_irony_grief_trigger_recorded_not_invented():
    pred = _predictor("alegria", 0.41)
    out = pred.predict("Que dia maravilhoso, perdi o emprego e ainda choveu.")
    assert out.rule_id == RULE_GRIEF
    assert any(t["trigger"] == "perdi" for t in out.triggers_matched)
    # Não inventa citação além do gatilho matched.
    for t in out.triggers_matched:
        assert set(t.keys()) <= {"trigger", "start", "end", "basis"}


def test_multiple_emotions_primary_from_network_when_no_rule():
    pred = _predictor("medo", 0.99)
    out = pred.predict("Fiquei feliz com o elogio, mas ainda com medo da apresentação.")
    assert out.ekman_emotion == "medo"
    assert out.heuristics_applied is False
    assert out.raw_primary_emotion == "medo"


def test_sub_emotion_keyword_and_default():
    sub_kw, src_kw = resolve_sub_emotion_with_source("medo", "Estou em pânico com a prova.")
    assert src_kw == "keyword_match"
    assert sub_kw.id in {"ansiedade", "panico", "medo"}

    sub_def, src_def = resolve_sub_emotion_with_source("alegria", "Hoje o dia transcorreu bem.")
    assert src_def == "default_primary"
    assert sub_def is not None


def test_empty_text_provenance():
    pred = _predictor("alegria", 0.9)
    out = pred.predict("   ")
    assert out.primary_emotion == "neutro"
    assert out.emotion_provenance["schema_version"] == 1
    assert out.emotion_provenance["heuristics"]["applied"] is False


def test_to_dict_includes_provenance_without_breaking_legacy_keys():
    pred = _predictor("neutro", 0.5)
    data = pred.predict("Hoje organizei a mesa.").to_dict()
    assert "raw_primary_emotion" in data
    assert "emotion_provenance" in data
    assert data["emotion_provenance"]["schema_version"] == 1
    assert "primary_emotion" in data
    assert "confidence" in data
