"""Development regression tests for experimental R5 revision (EMOTION_R5_REVISION).

Separated from the frozen 24-case audit battery and from R1/R3/R4 independent sets.
"""

from __future__ import annotations

import numpy as np
import pytest

from models.emotion_net import EKMAN_LABELS
from models.emotion_predictor import (
    RULE_ASSESSMENT_ANXIETY,
    RULE_ASSESSMENT_ANXIETY_VARIANT_REVISED,
    RULE_DISGUST,
    RULE_GRIEF,
    RULE_HOSTILITY,
    EmotionDiaryPredictor,
    match_assessment_anxiety_triggers_revised,
    resolve_r5_revision,
)
from models.emotion_taxonomy import strip_accents_text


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
        heuristic_profile="",
        **kwargs,
    )


@pytest.fixture
def revised() -> EmotionDiaryPredictor:
    return _pred(r5_revision="revised", r1_revision="original", r3_revision="original", r4_revision="original")


@pytest.fixture
def original() -> EmotionDiaryPredictor:
    return _pred(r5_revision="original", r1_revision="original", r3_revision="original", r4_revision="original")


def test_resolve_r5_defaults_and_rejects_invalid(monkeypatch):
    monkeypatch.delenv("EMOTION_R5_REVISION", raising=False)
    assert resolve_r5_revision() == "original"
    assert resolve_r5_revision("original") == "original"
    assert resolve_r5_revision("revised") == "revised"
    with pytest.raises(ValueError, match="EMOTION_R5_REVISION inválido"):
        resolve_r5_revision("nope")


def test_revised_r134_does_not_enable_r5(monkeypatch):
    monkeypatch.delenv("EMOTION_R5_REVISION", raising=False)
    pred = EmotionDiaryPredictor(
        pipeline=_StubPipeline(),
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=False,
        heuristic_profile="revised_r134",
    )
    assert pred.r1_revision == pred.r3_revision == pred.r4_revision == "revised"
    assert pred.r5_revision == "original"


def test_original_still_fires_on_comprovantes_substring(original: EmotionDiaryPredictor):
    out = original.predict("Arquivei os comprovantes de pagamento na pasta azul.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY


def test_revised_skips_comprovantes(revised: EmotionDiaryPredictor):
    out = revised.predict("Arquivei os comprovantes de pagamento na pasta azul.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_skips_testei_substring(revised: EmotionDiaryPredictor):
    out = revised.predict("Testei o microfone novo e ajustei o volume do fone.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_preserves_explicit_prova_anxiety(revised: EmotionDiaryPredictor):
    out = revised.predict("Estou ansioso demais com a prova de amanhã e não consigo dormir.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY
    assert out.ekman_emotion == "medo"
    assert out.emotion_provenance["heuristics"]["rule_variant"] == RULE_ASSESSMENT_ANXIETY_VARIANT_REVISED
    assert out.emotion_provenance["heuristic_revisions"]["r5"] == "revised"


def test_revised_preserves_entrevista_apavorado(revised: EmotionDiaryPredictor):
    out = revised.predict("Fico apavorado só de pensar na entrevista de emprego da sexta.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY


def test_revised_preserves_crise_panico(revised: EmotionDiaryPredictor):
    out = revised.predict("Tive uma crise de pânico no corredor antes do teste seletivo.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY


def test_revised_skips_admin_prazo(revised: EmotionDiaryPredictor):
    out = revised.predict("O prazo de entrega do formulário é sexta; já imprimi e assinei.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_skips_routine_exame(revised: EmotionDiaryPredictor):
    out = revised.predict("Marquei o exame de sangue de rotina e anotei o horário na agenda.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_preserves_exame_with_medo(revised: EmotionDiaryPredictor):
    out = revised.predict("Estou com muito medo do resultado de exame e a angústia não passa.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY


def test_revised_skips_negated_ansiedade(revised: EmotionDiaryPredictor):
    out = revised.predict("Não estou ansioso com o concurso; só quero revisar o material com calma.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_skips_third_party_citation(revised: EmotionDiaryPredictor):
    out = revised.predict(
        "Minha irmã disse que ficou ansiosa com a prova dela, mas eu só ouvi a conversa."
    )
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_skips_software_teste(revised: EmotionDiaryPredictor):
    out = revised.predict("Planejei o teste de usabilidade do aplicativo e separei as tarefas.")
    assert out.rule_id != RULE_ASSESSMENT_ANXIETY


def test_revised_preserves_prazo_with_preocupacao(revised: EmotionDiaryPredictor):
    out = revised.predict(
        "Estou inseguro com o prazo final do relatório e meu coração dispara à noite."
    )
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY


def test_revised_does_not_steal_r1_priority():
    pred = _pred(
        r5_revision="revised",
        r1_revision="revised",
        r3_revision="original",
        r4_revision="original",
    )
    out = pred.predict("Senti uma raiva enorme na entrevista porque mentiram sobre o salário.")
    assert out.rule_id == RULE_HOSTILITY


def test_revised_does_not_steal_r3_priority():
    pred = _pred(
        r5_revision="revised",
        r1_revision="original",
        r3_revision="revised",
        r4_revision="original",
    )
    out = pred.predict(
        "Estou em luto pelo falecimento da minha tia e a prova da faculdade ficou para depois."
    )
    assert out.rule_id == RULE_GRIEF


def test_revised_does_not_steal_r4_priority():
    pred = _pred(
        r5_revision="revised",
        r1_revision="original",
        r3_revision="original",
        r4_revision="revised",
    )
    out = pred.predict("Senti repulsa ao cheiro do laboratório antes do exame prático.")
    assert out.rule_id == RULE_DISGUST


def test_original_provenance_has_no_r5_variant(original: EmotionDiaryPredictor):
    out = original.predict("Estou ansioso com a prova de amanhã.")
    assert out.rule_id == RULE_ASSESSMENT_ANXIETY
    assert "rule_variant" not in out.emotion_provenance["heuristics"]


def test_matcher_word_boundary_unit():
    norm = strip_accents_text("Arquivei os comprovantes de pagamento.")
    assert match_assessment_anxiety_triggers_revised(norm) == []
    norm2 = strip_accents_text("Estou ansioso com a prova.")
    hits = match_assessment_anxiety_triggers_revised(norm2)
    assert any(h["trigger"] == "ansioso" for h in hits)
    assert all(h["basis"] == "normalized_word_boundary" for h in hits)
