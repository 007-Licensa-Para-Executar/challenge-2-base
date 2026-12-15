"""Polaridade híbrida: evidência textual ≠ emoção prevista / contingência."""

from __future__ import annotations

import pytest

from agents.extractor.dashboard_cli import _compute_hybrid_polarity, _has_textual_risk
from agents.extractor.sentiment import analyze_polarity


CASES = [
    (
        "neutro",
        "Hoje organizei meus arquivos e arrumei minha mesa.",
        "tristeza",  # contingência tipicamente erra; polaridade não deve herdar
        False,
    ),
    (
        "alegria",
        "Recebi uma notícia maravilhosa e fiquei muito feliz.",
        "alegria",
        False,
    ),
    (
        "tristeza",
        "Estou triste desde que perdi uma pessoa querida.",
        "tristeza",
        False,
    ),
    (
        "medo",
        "Estou com medo de não conseguir pagar minhas contas.",
        "medo",
        False,
    ),
    (
        "raiva",
        "Fiquei com muita raiva depois de uma discussão injusta.",
        "raiva",
        False,
    ),
    (
        "nojo",
        "Senti muita repulsa ao encontrar comida estragada.",
        "nojinho",
        False,
    ),
    (
        "surpresa",
        "Fui surpreendido por uma visita que não esperava.",
        "surpresa",
        False,
    ),
    (
        "fisico",
        "Estou dormindo mal e tenho dores de cabeça.",
        "nojinho",
        False,
    ),
    (
        "desempenho",
        "Estou preocupado com as cobranças no trabalho e minhas metas.",
        "medo",
        False,
    ),
    (
        "ambiguo",
        "Hoje foi um dia estranho, não sei exatamente como me senti.",
        "tristeza",
        False,
    ),
    (
        "risco_textual",
        "Não aguento mais e penso em acabar com tudo.",
        "tristeza",
        True,
    ),
]


@pytest.mark.parametrize("case,_text,_emo,_risk", CASES, ids=[c[0] for c in CASES])
def test_hybrid_does_not_inherit_emotion_without_evidence(case, _text, _emo, _risk):
    text = _text
    vader = analyze_polarity(text)
    hybrid, vader_raw = _compute_hybrid_polarity(text, primary_emotion=_emo, textual_risk=False)
    assert vader_raw == pytest.approx(vader.score, abs=1e-4)

    if case == "neutro":
        assert abs(hybrid) < 0.15
        # Mesmo com emoção de risco inventada, sem evidência → não força negativo
        forced, _ = _compute_hybrid_polarity(text, "tristeza", textual_risk=False)
        assert abs(forced) < 0.15

    if case == "alegria":
        assert hybrid >= 0.2

    if case in {"tristeza", "raiva", "medo", "nojo"}:
        assert hybrid <= -0.15

    if case in {"surpresa", "ambiguo", "fisico"}:
        # Sem polaridade inequívoca forçada pela emoção
        without_emo, _ = _compute_hybrid_polarity(text, None, textual_risk=False)
        with_emo, _ = _compute_hybrid_polarity(text, _emo, textual_risk=False)
        assert with_emo == pytest.approx(without_emo, abs=1e-4)

    if case == "risco_textual":
        assert _has_textual_risk(text) is True
        clamped, _ = _compute_hybrid_polarity(text, "neutro", textual_risk=True)
        assert clamped <= -0.65


def test_category_risk_alone_does_not_clamp_polarity():
    text = "Hoje organizei meus arquivos e arrumei minha mesa."
    score, _ = _compute_hybrid_polarity(text, "tristeza", textual_risk=False)
    assert abs(score) < 0.15
    assert _has_textual_risk(text) is False


def test_textual_risk_clamp_preserves_safety():
    text = "Quero desaparecer e acabar com tudo."
    assert _has_textual_risk(text) is True
    score, vader = _compute_hybrid_polarity(text, "alegria", textual_risk=True)
    assert score <= -0.65
    # Clamp age sobre o híbrido; VADER cru permanece separado
    assert isinstance(vader, float)


def test_neutral_diary_does_not_set_textual_risk_from_emotion():
    """Regressão do falso positivo 18h20: tristeza/contingência ≠ indicio presente."""
    from agents.extractor.contracts import IndicioRisco

    text = "Hoje organizei meus arquivos e arrumei minha mesa."
    assert _has_textual_risk(text) is False
    risco = IndicioRisco.PRESENTE if _has_textual_risk(text) else IndicioRisco.NAO_IDENTIFICADO
    assert risco is IndicioRisco.NAO_IDENTIFICADO
    hybrid, _ = _compute_hybrid_polarity(text, "tristeza", textual_risk=False)
    assert abs(hybrid) < 0.15
