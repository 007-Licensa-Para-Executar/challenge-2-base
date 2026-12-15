"""Testes do candidato Emotion-v2 SBERT (sem treino completo / sem download)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch

from evaluation.emotion_v2_selection import (
    PRIMARY_POLICIES,
    selection_score,
    passes_hard_constraints,
)
from models.emotion_net import EKMAN_LABELS
from models.emotion_sbert import (
    EmotionMultilabelHead,
    EmotionSbertPipeline,
    compute_pos_weight,
    optimize_thresholds,
)
from models.train_emotion_sbert import assert_isolation, evaluate_pipeline


class FakeE5Embedder:
    """Stub determinístico 384-D com a mesma interface mínima do SBERTEmbedder."""

    def __init__(self) -> None:
        self.model_name = "fake-e5"
        self.text_prefix = "query: "
        self.normalize_default = True
        self.local_files_only = True
        self._embedding_dim = 384

    @property
    def embedding_dim(self) -> int:
        return 384

    def fit(self, texts=None):  # noqa: ANN001
        return self

    def transform(self, texts, normalize=None):  # noqa: ANN001
        rows = []
        for t in texts:
            raw = (self.text_prefix + (t or "")).encode("utf-8")
            digest = hashlib.sha256(raw).digest()
            rng = np.random.RandomState(int.from_bytes(digest[:4], "little"))
            v = rng.randn(384).astype(np.float32)
            if normalize is None or normalize:
                v = v / (np.linalg.norm(v) + 1e-9)
            rows.append(v)
        return np.stack(rows, axis=0) if rows else np.zeros((0, 384), dtype=np.float32)

    def get_params(self, deep=True):  # noqa: ANN001
        return {
            "embedder": "fake",
            "model_name": self.model_name,
            "embedding_dim": 384,
            "text_prefix": self.text_prefix,
            "normalize_default": True,
        }


def _tiny_xy(n: int = 28, seed: int = 0):
    rng = np.random.RandomState(seed)
    texts = []
    Y = np.zeros((n, 7), dtype=np.int32)
    primaries = []
    for i in range(n):
        lab = i % 7
        Y[i, lab] = 1
        if rng.rand() < 0.15 and lab != 6:
            Y[i, (lab + 1) % 6] = 1  # multilabel ocasional (não força neutro junto)
        texts.append(f"relato sintético classe {EKMAN_LABELS[lab]} número {i}")
        primaries.append(EKMAN_LABELS[lab])
    return texts, Y, primaries


def test_label_order_official():
    assert list(EKMAN_LABELS) == [
        "medo",
        "tristeza",
        "raiva",
        "nojo",
        "surpresa",
        "alegria",
        "neutro",
    ]


def test_head_sigmoid_outputs_and_shapes():
    head = EmotionMultilabelHead(input_dim=384, n_labels=7, head_kind="mlp")
    x = torch.randn(5, 384)
    logits = head(x)
    assert logits.shape == (5, 7)
    probs = torch.sigmoid(logits).detach().numpy()
    assert np.all((probs >= 0.0) & (probs <= 1.0))

    linear = EmotionMultilabelHead(input_dim=384, n_labels=7, head_kind="linear")
    assert linear(x).shape == (5, 7)


def test_pos_weight_and_thresholds():
    Y = np.array([[1, 0, 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 1]], dtype=float)
    w = compute_pos_weight(np.vstack([Y] * 10))
    assert w.shape == (7,)
    assert w[0] < w[3]  # medo mais frequente → peso menor que nojo ausente

    P = np.clip(Y + 0.1, 0, 1)
    thr = optimize_thresholds(Y, P)
    assert thr.shape == (7,)


def test_train_infer_persist_roundtrip(tmp_path: Path):
    texts, Y, primaries = _tiny_xy()
    pipe = EmotionSbertPipeline(
        embedder=FakeE5Embedder(),  # type: ignore[arg-type]
        head_kind="mlp",
        hidden_dim=32,
        dropout=0.1,
        primary_policy="max_prob_active",
        random_state=42,
    )
    # Usa metade como val
    pipe.fit(texts[:20], Y[:20], texts[20:], Y[20:], epochs=3, batch_size=8, patience=2, lr=1e-2)

    probs = pipe.predict_proba(texts[:3])
    assert probs.shape == (3, 7)
    assert np.all((probs >= 0) & (probs <= 1))

    multi = pipe.predict_multilabel(["", "relato sintético classe neutro número 6"])
    assert isinstance(multi[0], list)

    empty = pipe.predict_primary_emotion("")
    assert "abstained" in empty
    assert empty["probabilities"].keys() == set(EKMAN_LABELS)

    invalid = pipe.decide_primary(np.array([np.nan] * 7))
    assert invalid.abstained is True
    assert invalid.abstention_reason == "non_finite_probabilities"

    out = tmp_path / "candidate_sbert"
    pipe.save(out)
    assert (out / "emotion_sbert_head.pt").exists()
    loaded = EmotionSbertPipeline.load(out)
    assert list(loaded.labels) == list(EKMAN_LABELS)
    p2 = loaded.predict_proba(texts[:2])
    np.testing.assert_allclose(probs[:2], p2, atol=1e-5)


def test_linear_head_trains(tmp_path: Path):
    texts, Y, _ = _tiny_xy(21, seed=1)
    pipe = EmotionSbertPipeline(
        embedder=FakeE5Embedder(),  # type: ignore[arg-type]
        head_kind="linear",
        primary_policy="max_prob",
        random_state=0,
    )
    pipe.fit(texts[:14], Y[:14], texts[14:], Y[14:], epochs=2, batch_size=7, patience=2)
    pipe.save(tmp_path / "lin")
    assert EmotionSbertPipeline.load(tmp_path / "lin").head_kind == "linear"


def test_primary_policies_and_abstention():
    pipe = EmotionSbertPipeline(
        embedder=FakeE5Embedder(),  # type: ignore[arg-type]
        primary_policy="max_prob_active",
    )
    pipe.head_ = EmotionMultilabelHead(384, 7, "linear")
    pipe.thresholds_ = np.full(7, 0.9)
    # Probabilidades baixas → abstenção
    d = pipe.decide_primary(np.full(7, 0.1))
    assert d.abstained is True
    assert d.primary_emotion is None

    pipe.primary_policy = "max_prob"
    d2 = pipe.decide_primary(np.array([0.01, 0.02, 0.03, 0.04, 0.05, 0.9, 0.1]))
    assert d2.abstained is False
    assert d2.primary_emotion == "alegria"

    pipe.primary_policy = "relative_threshold"
    pipe.thresholds_ = np.array([0.5, 0.5, 0.5, 0.5, 0.5, 0.2, 0.5])
    d3 = pipe.decide_primary(np.array([0.1, 0.1, 0.1, 0.1, 0.1, 0.25, 0.1]))
    assert d3.primary_emotion == "alegria"
    assert "relative_threshold" in PRIMARY_POLICIES


def test_multilabel_preserved_in_eval(tmp_path: Path):
    texts, Y, primaries = _tiny_xy(14)
    # Força uma linha multilabel
    Y[0] = np.array([1, 0, 1, 0, 0, 0, 0])
    df = pd.DataFrame({"text": texts, "primary_emotion": primaries})
    for j, lab in enumerate(EKMAN_LABELS):
        df[lab] = Y[:, j]
    pipe = EmotionSbertPipeline(
        embedder=FakeE5Embedder(),  # type: ignore[arg-type]
        head_kind="mlp",
        hidden_dim=16,
        random_state=3,
    )
    pipe.fit(texts, Y, texts, Y, epochs=2, batch_size=7, patience=1)
    rep = evaluate_pipeline(pipe, df)
    assert rep["multilabel"]["f1_macro"] >= 0.0
    assert set(rep["multilabel"]["per_class"]) == set(EKMAN_LABELS)


def test_selection_score_deterministic():
    m = {
        "multilabel_f1_macro": 0.6,
        "primary_f1_macro": 0.5,
        "recall_medo_primary": 0.4,
        "recall_nojo_primary": 0.3,
        "neutro_primary_accuracy": 0.7,
        "primary_f1_macro_long": 0.4,
        "abstention_rate": 0.05,
        "mean_confidence_on_primary_errors": 0.5,
        "primary_policy": "max_prob_active",
    }
    s1 = selection_score(m)
    s2 = selection_score(m)
    assert s1 == s2
    ok, fails = passes_hard_constraints(m)
    assert ok and fails == []


def test_assert_isolation_blocks_baseline_paths():
    with pytest.raises(RuntimeError):
        assert_isolation(Path("dist/emotion-v2/baseline_tfidf"))
    with pytest.raises(RuntimeError):
        assert_isolation(Path("dist/theme-v2/balanced"))
    assert_isolation(Path("dist/emotion-v2/candidate_sbert"))


def test_prepared_splits_no_leakage_and_baseline_intact():
    root = Path("data/prepared/emotion_v2/goemotions_splits")
    if not (root / "train.csv").exists():
        pytest.skip("splits preparados ausentes")
    dfs = {n: pd.read_csv(root / f"{n}.csv") for n in ("train", "validation", "test")}
    for n, df in dfs.items():
        assert list(EKMAN_LABELS) == [c for c in EKMAN_LABELS if c in df.columns]
        assert (df[EKMAN_LABELS].sum(axis=1) >= 1).all()
    ids = {n: set(dfs[n]["id"].astype(str)) for n in dfs}
    texts = {n: set(dfs[n]["text"].astype(str).str.strip().str.lower()) for n in dfs}
    assert not (ids["train"] & ids["validation"])
    assert not (ids["train"] & ids["test"])
    assert not (texts["train"] & texts["test"])

    baseline = Path("dist/emotion-v2/baseline_tfidf/emotion_classifier.joblib")
    assert baseline.exists(), "baseline TF-IDF deve permanecer intacta"
    # Candidato ainda não treinado por completo — ausência OK
    assert not Path("dist/emotion_classifier.joblib").exists()


def test_embeddings_dim_contract_with_fake():
    emb = FakeE5Embedder().transform(["a", "b", "c"])
    assert emb.shape == (3, 384)
    assert np.allclose(np.linalg.norm(emb, axis=1), 1.0, atol=1e-5)
