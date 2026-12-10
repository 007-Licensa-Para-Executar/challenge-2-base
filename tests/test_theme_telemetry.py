"""Testes da consolidação sanitizada da rede temática e telemetria."""

from __future__ import annotations

import json

import pytest

from evaluation.theme_telemetry import summarize_theme_and_telemetry


def test_theme_telemetry_computes_f1_abstention_confusion_latency_and_coverage():
    rows = [
        {"expected_theme": "vinculos", "predicted_theme": "vinculos", "confidence": 0.91, "latency_ms": 12.0},
        {"expected_theme": "vinculos", "predicted_theme": "rupturas", "confidence": 0.84, "latency_ms": 18.0},
        {"expected_theme": "desempenho", "predicted_theme": "desempenho", "confidence": 0.88, "latency_ms": 15.0},
        {"expected_theme": "desempenho", "predicted_theme": "desempenho", "confidence": 0.42, "latency_ms": 20.0},
        {"expected_theme": "fisico", "predicted_theme": None, "status": "error", "error_code": "timeout", "latency_ms": 100.0},
    ]
    report = summarize_theme_and_telemetry(rows, abstain_threshold=0.60)

    assert report["denominators"] == {
        "total_samples": 5,
        "determinate_samples": 3,
        "abstained_samples": 1,
        "error_samples": 1,
    }
    assert report["theme"]["abstention_rate"] == 0.2
    assert report["coverage"]["determinate_coverage"] == 0.6
    assert report["errors"] == {"count": 1, "error_rate": 0.2, "by_code": {"timeout": 1}}
    assert report["theme"]["confusion_matrix"]["vinculos"] == {"vinculos": 1, "rupturas": 1, "desempenho": 0}
    assert report["theme"]["macro_f1"] is not None
    assert report["latency_ms"]["p50"] == 18.0
    assert report["latency_ms"]["p95"] == 100.0

    raw = json.dumps(report, ensure_ascii=False)
    for forbidden in ("patient_id", "record_id", "entry_id", "user_id", "vinculos", "timeout"):
        if forbidden in ("vinculos", "timeout"):
            continue
        assert forbidden not in raw


def test_theme_telemetry_rejects_sensitive_fields():
    with pytest.raises(ValueError, match="Campo proibido"):
        summarize_theme_and_telemetry([{"patient_id": "patient_ana", "expected_theme": "vinculos"}])