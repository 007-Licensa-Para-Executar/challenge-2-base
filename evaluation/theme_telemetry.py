"""Consolidação sanitizada de rede temática, abstenção, latência, erros e cobertura."""

from __future__ import annotations

import math
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

FORBIDDEN_KEYS = frozenset(
    {
        "text",
        "question",
        "original_text",
        "treated_text",
        "patient_id",
        "record_id",
        "entry_id",
        "user_id",
    }
)


def _p50(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(float(statistics.median(values)), 4)


def _p95(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(float(ordered[idx]), 4)


def _macro_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> float | None:
    if not y_true or not labels:
        return None
    scores: list[float] = []
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred, strict=True) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred, strict=True) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred, strict=True) if t == label and p != label)
        denom = 2 * tp + fp + fn
        scores.append((2 * tp / denom) if denom > 0 else 0.0)
    return round(float(statistics.mean(scores)), 4)


def _assert_sanitized(payload: Any) -> None:
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            if str(key).casefold() in FORBIDDEN_KEYS:
                raise ValueError(f"Campo proibido detectado no relatório: {key}")
            _assert_sanitized(value)
    elif isinstance(payload, (list, tuple)):
        for item in payload:
            _assert_sanitized(item)


def summarize_theme_and_telemetry(
    records: Iterable[Mapping[str, Any]],
    *,
    abstain_threshold: float = 0.0,
) -> dict[str, Any]:
    """Consolida métricas da rede temática e telemetria sem conteúdo ou identificadores."""
    if not 0.0 <= abstain_threshold <= 1.0:
        raise ValueError("abstain_threshold deve estar entre 0.0 e 1.0")

    rows = list(records)
    total = len(rows)
    if total == 0:
        summary = {
            "denominators": {
                "total_samples": 0,
                "determinate_samples": 0,
                "abstained_samples": 0,
                "error_samples": 0,
            },
            "theme": {
                "macro_f1": None,
                "accuracy": None,
                "abstention_rate": None,
                "confusion_matrix": {},
            },
            "coverage": {"determinate_coverage": None},
            "errors": {"count": 0, "error_rate": None, "by_code": {}},
            "latency_ms": {"p50": None, "p95": None},
        }
        _assert_sanitized(summary)
        return summary

    y_true_det: list[str] = []
    y_pred_det: list[str] = []
    abstained_count = 0
    error_count = 0
    error_codes: Counter[str] = Counter()
    latencies: list[float] = []

    for row in rows:
        _assert_sanitized(row)
        latency = row.get("latency_ms")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool) and math.isfinite(latency):
            latencies.append(float(latency))

        status = str(row.get("status", "ok"))
        if status == "error":
            error_count += 1
            code = str(row.get("error_code") or "unknown_error")
            error_codes[code] += 1
            continue

        confidence = row.get("confidence")
        is_abstained = bool(row.get("abstained", False)) or (
            isinstance(confidence, (int, float))
            and not isinstance(confidence, bool)
            and abstain_threshold > 0.0
            and float(confidence) < abstain_threshold
        )
        if is_abstained:
            abstained_count += 1
            continue

        expected = row.get("expected_theme")
        predicted = row.get("predicted_theme")
        if expected is not None and predicted is not None:
            y_true_det.append(str(expected))
            y_pred_det.append(str(predicted))

    determinate_count = len(y_true_det)
    labels = sorted(set(y_true_det) | set(y_pred_det))
    confusion: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in labels} for actual in labels
    }
    for actual, pred in zip(y_true_det, y_pred_det, strict=True):
        confusion[actual][pred] += 1

    accuracy = (
        round(sum(1 for t, p in zip(y_true_det, y_pred_det, strict=True) if t == p) / determinate_count, 4)
        if determinate_count > 0
        else None
    )

    summary = {
        "denominators": {
            "total_samples": total,
            "determinate_samples": determinate_count,
            "abstained_samples": abstained_count,
            "error_samples": error_count,
        },
        "theme": {
            "macro_f1": _macro_f1(y_true_det, y_pred_det, labels),
            "accuracy": accuracy,
            "abstention_rate": round(abstained_count / total, 4),
            "confusion_matrix": confusion,
        },
        "coverage": {
            "determinate_coverage": round(determinate_count / total, 4),
        },
        "errors": {
            "count": error_count,
            "error_rate": round(error_count / total, 4),
            "by_code": dict(error_codes),
        },
        "latency_ms": {
            "p50": _p50(latencies),
            "p95": _p95(latencies),
        },
    }
    _assert_sanitized(summary)
    return summary