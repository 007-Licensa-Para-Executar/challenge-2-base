"""Development regression tests for experimental R3 revision (EMOTION_R3_REVISION).

Separated from the frozen 49-case audit battery. Freeze tests keep original R3.
"""

from __future__ import annotations

import numpy as np
import pytest

from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_DISGUST,
    RULE_GRIEF,
    RULE_GRIEF_VARIANT_REVISED,
    RULE_HOSTILITY,
    EmotionDiaryPredictor,
    match_grief_triggers_revised,
    resolve_r3_revision,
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
        r3_revision="revised",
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
        r3_revision="original",
        r4_revision="original",
    )


def test_resolve_r3_defaults_original(monkeypatch):
    monkeypatch.delenv("EMOTION_R3_REVISION", raising=False)
    assert resolve_r3_revision() == "original"
    assert resolve_r3_revision("revised") == "revised"


def test_original_r3_still_fires_on_perdi_emprego(original: EmotionDiaryPredictor):
    out = original.predict("Perdi o emprego ontem e ainda não sei como pagar o aluguel.")
    assert out.rule_id == RULE_GRIEF
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_revised_preserves_explicit_luto(revised: EmotionDiaryPredictor):
    out = revised.predict("Estou em luto profundo depois do enterro da minha mãe.")
    assert out.rule_id == RULE_GRIEF
    assert out.ekman_emotion == "tristeza"
    assert out.emotion_provenance["heuristics"]["rule_variant"] == RULE_GRIEF_VARIANT_REVISED


def test_revised_preserves_falecimento_familiar(revised: EmotionDiaryPredictor):
    out = revised.predict("Desde o falecimento do meu pai, as noites ficaram longas.")
    assert out.rule_id == RULE_GRIEF


def test_revised_preserves_tio_morreu(revised: EmotionDiaryPredictor):
    out = revised.predict("Meu tio morreu na madrugada e a casa ficou em silêncio.")
    assert out.rule_id == RULE_GRIEF
    assert any(t["trigger"] == "morreu" for t in out.triggers_matched)


def test_revised_preserves_saudade_dolorosa(revised: EmotionDiaryPredictor):
    out = revised.predict("Sinto uma saudade que dói quando passo pela casa vazia.")
    assert out.rule_id == RULE_GRIEF


def test_revised_skips_perda_emprego(revised: EmotionDiaryPredictor):
    out = revised.predict("Perdi o emprego ontem e ainda não sei como pagar o aluguel.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_perda_objeto(revised: EmotionDiaryPredictor):
    out = revised.predict("Perdi as chaves do apartamento no supermercado.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_perda_oportunidade(revised: EmotionDiaryPredictor):
    out = revised.predict("Perdi a vaga da bolsa porque enviei o formulário atrasado.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_figurado(revised: EmotionDiaryPredictor):
    out = revised.predict("Perdi o fio da conversa no meio da apresentação.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_negacao(revised: EmotionDiaryPredictor):
    out = revised.predict("Não perdi ninguém; só estou organizando fotos antigas da família.")
    assert out.rule_id != RULE_GRIEF
    assert match_grief_triggers_revised(
        "nao perdi ninguem; so estou organizando fotos antigas da familia."
    ) == []


def test_revised_skips_ironia_onibus(revised: EmotionDiaryPredictor):
    out = revised.predict("Que sorte maravilhosa: perdi o ônibus e ainda molhei o caderno na chuva.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_noticia_ator(revised: EmotionDiaryPredictor):
    out = revised.predict("Li que o ator morreu, mas eu não o conhecia pessoalmente.")
    assert out.rule_id != RULE_GRIEF


def test_revised_skips_third_party_citation(revised: EmotionDiaryPredictor):
    out = revised.predict("Minha colega disse que está em luto, mas eu só escutei em silêncio.")
    assert out.rule_id != RULE_GRIEF


def test_revised_fires_when_network_already_tristeza():
    pred = EmotionDiaryPredictor(
        pipeline=_StubPipeline(primary="tristeza", confidence=0.91),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="",
        r3_revision="revised",
        r4_revision="original",
    )
    out = pred.predict("Estou em luto e ainda choro quando lembro dela.")
    assert out.rule_id == RULE_GRIEF
    assert out.label_changed is False
    assert out.confidence_changed is False or out.confidence >= 0.90


def test_revised_does_not_alter_r1(revised: EmotionDiaryPredictor):
    out = revised.predict("Fiquei com muita raiva depois de uma discussão injusta.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_does_not_alter_r4_original_path(revised: EmotionDiaryPredictor):
    out = revised.predict("Senti muita repulsa ao encontrar comida estragada.")
    assert out.rule_id == RULE_DISGUST
    assert "rule_variant" not in out.emotion_provenance["heuristics"]
