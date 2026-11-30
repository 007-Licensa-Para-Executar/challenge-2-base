"""Monitoramento de perfil de referência e detecção de drift em produção."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

_TOKEN_RE = re.compile(r"\b\w{2,}\b")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def build_reference_profile(
    texts: list[str],
    labels: list[str],
    classes: list[str],
) -> dict[str, Any]:
    """Extrai perfil estatístico e vocabular de referência para detectar drift futuro."""
    vocab: set[str] = set()
    lengths: list[int] = []
    for text in texts:
        vocab.update(_tokenize(text))
        lengths.append(len(text))

    counts = Counter(labels)
    total = max(len(labels), 1)
    class_distribution = {cls: counts.get(cls, 0) / total for cls in classes}
    mean_len = sum(lengths) / max(len(lengths), 1)
    return {
        "sample_count": len(texts),
        "vocab_size": len(vocab),
        "vocabulary": sorted(vocab),
        "mean_char_length": round(mean_len, 2),
        "class_distribution": class_distribution,
    }


def check_drift(
    reference_profile: dict[str, Any],
    recent_texts: list[str],
    pipeline: Any | None = None,
    oov_threshold: float = 0.45,
    low_conf_threshold: float = 0.40,
    low_confidence_cutoff: float = 0.45,
) -> dict[str, Any]:
    """Avalia drift vocabular (OOV) e de confiança nas predições recentes."""
    if not recent_texts:
        return {
            "drift_detected": False,
            "reasons": [],
            "sample_count": 0,
            "oov_rate": 0.0,
            "low_confidence_rate": 0.0,
            "mean_char_length": 0.0,
            "predicted_distribution": {},
        }

    ref_vocab = set(reference_profile.get("vocabulary", []))
    total_tokens = 0
    oov_tokens = 0
    for text in recent_texts:
        tokens = _tokenize(text)
        total_tokens += len(tokens)
        oov_tokens += sum(1 for tok in tokens if tok not in ref_vocab)

    oov_rate = oov_tokens / max(total_tokens, 1)
    mean_char_length = sum(len(t) for t in recent_texts) / len(recent_texts)

    low_conf_rate = 0.0
    predicted_distribution: dict[str, float] = {}
    if pipeline is not None and hasattr(pipeline, "predict_proba"):
        probs = pipeline.predict_proba(recent_texts)
        classes = [str(c) for c in pipeline.classes_]
        max_probs = [float(max(row)) for row in probs]
        low_conf_rate = sum(1 for p in max_probs if p < low_confidence_cutoff) / len(max_probs)
        preds = [classes[int(max(range(len(row)), key=lambda idx: row[idx]))] for row in probs]
        counts = Counter(preds)
        predicted_distribution = {cls: counts.get(cls, 0) / len(preds) for cls in classes}

    reasons: list[str] = []
    if oov_rate > oov_threshold:
        reasons.append("high_oov_rate")
    if pipeline is not None and low_conf_rate > low_conf_threshold:
        reasons.append("high_low_confidence_rate")

    return {
        "drift_detected": bool(reasons),
        "reasons": reasons,
        "sample_count": len(recent_texts),
        "oov_rate": round(oov_rate, 4),
        "low_confidence_rate": round(low_conf_rate, 4),
        "mean_char_length": round(mean_char_length, 2),
        "predicted_distribution": predicted_distribution,
    }
