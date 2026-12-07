"""Contract tests with controlled weights, independent of local trained artefacts."""

import sys
from types import SimpleNamespace

import joblib
import numpy as np
import pytest
import torch
from sklearn.feature_extraction.text import TfidfVectorizer

from models.embedder import ClinicalTextEmbedder
from models.predictor import ClinicalThemePredictor, DiaryTopicBreakdown, TopicDistribution
from models.sbert_embedder import SBERTEmbedder
from models.torch_mlp import THEME_CLASSES, ClinicalThemeMLP


@pytest.mark.parametrize("flags", [[], ["--destrinchar"]])
def test_cli_distinguishes_abstention_from_candidate_score(predictor, monkeypatch, capsys, flags):
    import models.predictor as module

    monkeypatch.setattr(module, "ClinicalThemePredictor", lambda: predictor)
    monkeypatch.setattr("sys.argv", ["predictor", "--text", "palavras desconhecidas aqui.", *flags])
    module.main()
    output = capsys.readouterr().out
    assert "outros" in output
    assert "below_threshold" in output
    assert "Candidato" in output
    assert "não calibrado" in output


@pytest.fixture
def components():
    """A real MLP wired to controlled features; these are not quality benchmarks."""
    vectorizer = TfidfVectorizer().fit(THEME_CLASSES)
    model = ClinicalThemeMLP(input_dim=len(vectorizer.vocabulary_), num_classes=len(THEME_CLASSES))
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        model.temperature.fill_(1.0)
        model.bn1.weight.fill_(1.0)
        model.bn1.running_mean.zero_()
        model.bn1.running_var.fill_(1.0)
        for idx, theme in enumerate(THEME_CLASSES):
            model.fc1.weight[idx, vectorizer.vocabulary_[theme]] = 1.0
            model.fc2.weight[idx, idx] = 1.0
            model.fc3.weight[idx, idx] = 20.0
    return model, vectorizer


@pytest.fixture
def predictor(components):
    model, vectorizer = components
    return ClinicalThemePredictor(model=model, vectorizer=vectorizer)


def test_initialization_from_injected_components(predictor):
    assert isinstance(predictor.model, ClinicalThemeMLP)
    assert not predictor.model.training


def test_load_artefacts_created_in_temporary_directory(components, tmp_path):
    model, vectorizer = components
    model_path = tmp_path / "pesos.pt"
    vectorizer_path = tmp_path / "vetorizador.joblib"
    torch.save(model.state_dict(), model_path)
    joblib.dump(vectorizer, vectorizer_path)
    loaded = ClinicalThemePredictor(model_path=model_path, vectorizer_path=vectorizer_path)
    assert loaded.predict_text("desempenho").primary_theme == "desempenho"


def test_load_embedder_checkpoint_without_phantom_embedding_bag(tmp_path):
    """Garante carregamento sem EmbeddingBag fantasma e com normalização L2 na inferência."""
    embedder = ClinicalTextEmbedder(embedding_dim=16, max_features=50, init_strategy="gaussian")
    embedder.fit(["desempenho trabalho", "vinculos familia", "fisico sono"])
    model = ClinicalThemeMLP(input_dim=16, num_classes=len(THEME_CLASSES), norm_type="layer_norm")
    with torch.no_grad():
        model.temperature.copy_(torch.tensor([1.35]))

    model_path = tmp_path / "mlp.pt"
    emb_path = tmp_path / "embedder.joblib"
    torch.save(model.state_dict(), model_path)
    joblib.dump(embedder, emb_path)

    loaded = ClinicalThemePredictor(model_path=model_path, vectorizer_path=emb_path)
    assert loaded.model.embedding_bag is None
    assert loaded.score_semantics == "temperature_scaled_softmax"
    encoded = loaded._encode_text("desempenho trabalho")
    np.testing.assert_allclose(np.linalg.norm(encoded, axis=1), np.ones(1), atol=1e-5)


def test_saved_sbert_uses_cpu_and_cached_model_only(tmp_path, monkeypatch):
    calls = []

    def load_model(name, *, device, local_files_only):
        calls.append((device, local_files_only))
        return SimpleNamespace(get_embedding_dimension=lambda: 384)

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(
        SentenceTransformer=load_model,
    ))
    embedder_path = tmp_path / "embedder.joblib"
    model_path = tmp_path / "pesos.pt"
    joblib.dump(SBERTEmbedder(), embedder_path)
    torch.save(ClinicalThemeMLP(input_dim=384).state_dict(), model_path)

    predictor = ClinicalThemePredictor(model_path=model_path, vectorizer_path=embedder_path)
    assert predictor.vectorizer.embedding_dim == 384
    assert calls == [("cpu", True)]
    assert SBERTEmbedder().embedding_dim == 384
    assert calls[-1] == ("cpu", False)


def test_legacy_weights_cannot_be_interpreted_as_six_new_themes(components, tmp_path):
    _, vectorizer = components
    model = ClinicalThemeMLP(input_dim=len(vectorizer.vocabulary_), num_classes=9)
    weights = tmp_path / "legacy.pt"
    torch.save(model.state_dict(), weights)

    with pytest.raises(ValueError, match="taxonomia atual de seis temas"):
        ClinicalThemePredictor(vectorizer=vectorizer, model_path=weights)


def test_missing_artefacts_are_explicit(tmp_path):
    with pytest.raises(FileNotFoundError, match="Vetorizador/Embedder"):
        ClinicalThemePredictor(vectorizer_path=tmp_path / "missing.joblib")


def test_missing_weights_are_explicit(components, tmp_path):
    _, vectorizer = components
    with pytest.raises(FileNotFoundError, match="Pesos"):
        ClinicalThemePredictor(vectorizer=vectorizer, model_path=tmp_path / "missing.pt")


def test_scores_do_not_claim_multiple_topics(predictor):
    result = predictor.predict_text("desempenho")
    assert isinstance(result, TopicDistribution)
    assert result.primary_theme == "desempenho"
    assert result.candidate_theme == "desempenho"
    assert not result.is_fallback
    assert result.abstention_reason is None
    assert result.score_semantics == "uncalibrated_softmax"
    assert sum(result.probabilities.values()) == pytest.approx(1, abs=0.001)
    assert sum(result.percentages.values()) == pytest.approx(100, abs=0.1)
    assert len(result.top_topics) == 1
    assert result.ranking[0]["tema"] == "desempenho"
    assert result.to_dict()["score_semantics"] == "uncalibrated_softmax"


def test_low_score_abstention_keeps_candidate_score(predictor):
    result = predictor.predict_text("vocabulário desconhecido")
    assert result.is_fallback
    assert result.primary_theme == "outros"
    assert result.candidate_theme in THEME_CLASSES
    assert result.confidence == pytest.approx(1 / len(THEME_CLASSES), abs=0.0001)
    assert result.abstention_reason == "below_threshold"
    assert result.top_topics == []


def test_empty_input_does_not_fabricate_confidence(predictor, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Empty input must not invoke the model")

    monkeypatch.setattr(predictor.model, "predict_proba", forbidden)
    result = predictor.predict_text(" \r\n ")
    assert result.primary_theme == "outros"
    assert result.confidence == 0
    assert result.candidate_theme is None
    assert result.abstention_reason == "empty_input"
    assert sum(result.probabilities.values()) == 0
    assert result.ranking == []

    num_result = predictor.predict_text("12345 67890 !@#")
    assert num_result.primary_theme == "outros"
    assert num_result.confidence == 0
    assert num_result.candidate_theme is None
    assert num_result.abstention_reason == "non_textual_input"
    assert num_result.is_fallback


def test_segment_weights_are_measured_character_shares(predictor):
    text = "desempenho desempenho. vinculos vinculos vinculos. fisico fisico."
    result = predictor.destrinchar_diario(text, min_segment_chars=3)
    assert isinstance(result, DiaryTopicBreakdown)
    assert len(result.segments) == 3
    assert [s.theme for s in result.segments] == ["desempenho", "vinculos", "fisico"]
    count = sum(len(s.quote) for s in result.segments)
    assert result.analyzed_chars == count
    assert result.total_chars == len(text)
    assert result.omitted_chars == len(text) - count
    assert result.coverage_ratio == pytest.approx(count / len(text))
    assert result.weight_basis == "analyzed_characters"
    assert result.topic_weights["vinculos"] == pytest.approx(
        100 * len(result.segments[1].quote) / count, abs=0.01
    )
    assert sum(result.topic_weights.values()) == pytest.approx(100, abs=0.1)
    assert result.topic_weights["autopercepcao"] == 0
    for segment in result.segments:
        assert text[segment.start_char : segment.end_char] == segment.quote


def test_unicode_crlf_and_short_segment_coverage(predictor):
    text = "Oi!\r\n  vinculos 🧡 desempenho desempenho!\r\nSim."
    result = predictor.destrinchar_diario(text, min_segment_chars=15)
    assert len(result.segments) == 1
    segment = result.segments[0]
    assert text[segment.start_char : segment.end_char] == segment.quote
    assert segment.quote == "vinculos 🧡 desempenho desempenho!"
    assert result.omitted_chars == len(text) - len(segment.quote)
    assert 0 < result.coverage_ratio < 1


def test_no_segments_has_no_textual_distribution(predictor):
    result = predictor.destrinchar_diario("desempenho", min_segment_chars=15)
    assert result.global_theme == "desempenho"
    assert sum(result.theme_percentages.values()) == pytest.approx(100, abs=0.1)
    assert sum(result.topic_weights.values()) == 0
    assert result.detected_topics == []
    assert result.analyzed_chars == 0
    assert result.omitted_chars == len("desempenho")
    assert result.coverage_ratio == 0


def test_empty_breakdown_has_zero_coverage(predictor):
    result = predictor.destrinchar_diario("")
    assert result.global_confidence == 0
    assert result.total_chars == result.analyzed_chars == result.omitted_chars == 0
    assert result.coverage_ratio == 0
    assert result.detected_topics == []
    assert sum(result.topic_weights.values()) == 0


def test_batch_preserves_order_and_abstention(predictor):
    results = predictor.predict_batch(["desempenho", "vinculos", ""])
    assert [r.primary_theme for r in results] == ["desempenho", "vinculos", "outros"]


def test_predict_batch_matches_predict_text_and_handles_empty_list(predictor):
    assert predictor.predict_batch([]) == []
    samples = ["desempenho", " ", "12345!", "vinculos", "palavras desconhecidas"]
    batched = predictor.predict_batch(samples, threshold=0.45)
    singles = [predictor.predict_text(s, threshold=0.45) for s in samples]
    assert len(batched) == len(singles)
    for b, s in zip(batched, singles, strict=True):
        assert b.primary_theme == s.primary_theme
        assert b.candidate_theme == s.candidate_theme
        assert b.is_fallback == s.is_fallback
        assert b.abstention_reason == s.abstention_reason
        assert b.confidence == pytest.approx(s.confidence, abs=1e-4)
        assert b.percentages == s.percentages


@pytest.mark.parametrize("threshold", [-0.1, 1.1, float("nan")])
def test_invalid_threshold_rejected(predictor, threshold):
    with pytest.raises(ValueError, match="threshold"):
        predictor.predict_text("desempenho", threshold=threshold)


def test_invalid_segment_configuration_rejected(predictor):
    with pytest.raises(ValueError, match="positivo"):
        predictor.destrinchar_diario("desempenho", min_segment_chars=0)
    with pytest.raises(ValueError, match="segment_threshold"):
        predictor.destrinchar_diario("desempenho", segment_threshold=2)


def test_short_clinical_segments_kept_by_default_and_multi_theme_resolved(predictor):
    # "desempenho." (11 chars) and "vinculos." (9 chars) would be dropped with old default=15.
    text = "desempenho. vinculos."
    result = predictor.destrinchar_diario(text)
    assert len(result.segments) == 2
    assert [s.theme for s in result.segments] == ["desempenho", "vinculos"]
    assert result.composition_percentages is not None
    assert sum(result.composition_percentages.values()) == pytest.approx(100, abs=0.1)


def test_multi_theme_global_abstention_resolves_from_confident_segments(predictor):
    # Mixed unknown + clear segments: if global abstains, segments still resolve global_theme.
    text = "desempenho. vinculos vinculos. palavras desconhecidas."
    result = predictor.destrinchar_diario(text, threshold=0.99, segment_threshold=0.50)
    assert result.global_theme == "vinculos"
    assert result.global_abstention_reason is None


def test_destrinchar_ignores_non_textual_input_and_segments(predictor):
    only_nums = predictor.destrinchar_diario("1234567890")
    assert only_nums.segments == []
    assert only_nums.analyzed_chars == 0
    assert only_nums.global_abstention_reason == "non_textual_input"

    mixed = predictor.destrinchar_diario("desempenho desempenho. 1234567890.")
    assert len(mixed.segments) == 1
    assert mixed.segments[0].theme == "desempenho"
    assert mixed.topic_weights["desempenho"] == pytest.approx(100.0)


def test_margin_based_abstention_triggers_low_margin_fallback(predictor):
    # "desempenho vinculos" creates a near-tie between two clinical classes.
    res = predictor.predict_text("desempenho vinculos", threshold=0.20, min_margin=0.25)
    assert res.is_fallback
    assert res.primary_theme == "outros"
    assert res.abstention_reason == "low_margin"


def test_conjunction_splitting_separates_multi_theme_long_sentence(predictor):
    text = "desempenho desempenho desempenho e vinculos vinculos vinculos"
    breakdown = predictor.destrinchar_diario(text, threshold=0.35, segment_threshold=0.35)
    assert len(breakdown.segments) == 2
    assert [s.theme for s in breakdown.segments] == ["desempenho", "vinculos"]
    for seg in breakdown.segments:
        assert text[seg.start_char : seg.end_char] == seg.quote


def test_long_multi_paragraph_diary_preserves_late_themes_and_exact_spans(predictor):
    early = "desempenho desempenho desempenho no contexto atual. " * 25
    late = "rupturas rupturas rupturas no fechamento do relato. " * 10
    text = (early + "\n\n" + late).strip()
    assert len(text) > 1800

    breakdown = predictor.destrinchar_diario(text, threshold=0.35, segment_threshold=0.35)
    assert breakdown.total_chars == len(text)
    assert breakdown.coverage_ratio > 0.9
    assert breakdown.topic_weights["desempenho"] > 50.0
    assert breakdown.topic_weights["rupturas"] > 15.0
    assert sum(breakdown.topic_weights.values()) == pytest.approx(100.0, abs=0.1)
    assert "rupturas" in breakdown.detected_topics
    for seg in breakdown.segments:
        assert text[seg.start_char : seg.end_char] == seg.quote
