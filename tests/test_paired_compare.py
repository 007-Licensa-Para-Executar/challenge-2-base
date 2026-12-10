"""Testes da comparação pareada base vs. candidato."""

from __future__ import annotations

import pytest

from evaluation.paired_compare import build_paired_comparison, compute_delta, validate_same_fixture


def test_paired_comparison_computes_deltas_and_preserves_denominators():
    base = {
        "dataset_sha256": "abc123",
        "recall_at_k": 0.75,
        "correct_abstention_rate": 0.50,
        "denominators": {"positive_questions": 4, "negative_questions": 2},
        "details": [{"query_id": "q1"}, {"query_id": "q2"}],
    }
    candidate = {
        "dataset_sha256": "abc123",
        "recall_at_k": 1.00,
        "correct_abstention_rate": 0.50,
        "denominators": {"positive_questions": 4, "negative_questions": 2},
        "details": [{"query_id": "q2"}, {"query_id": "q1"}],
    }
    comp = build_paired_comparison(
        base,
        candidate,
        section_name="retrieval",
        metric_keys=["recall_at_k", "correct_abstention_rate"],
        denominators_by_metric={
            "recall_at_k": "positive_questions",
            "correct_abstention_rate": "negative_questions",
        },
    )
    assert comp["paired_cases"] == 2
    assert comp["metrics"]["recall_at_k"]["delta"] == 0.25
    assert comp["metrics"]["recall_at_k"]["denominators"] == {"base": 4, "candidate": 4}
    assert comp["metrics"]["correct_abstention_rate"]["delta"] == 0.0
    assert comp["metrics"]["correct_abstention_rate"]["denominators"] == {"base": 2, "candidate": 2}


def test_delta_handles_missing_values_explicitly():
    assert compute_delta(None, 0.8) is None
    assert compute_delta(0.8, None) is None
    assert compute_delta(True, 1.0) is None


def test_rejects_mismatched_cases_or_dataset_hash():
    base = {"dataset_sha256": "hash_a", "details": [{"query_id": "q1"}]}
    cand_diff_hash = {"dataset_sha256": "hash_b", "details": [{"query_id": "q1"}]}
    cand_diff_ids = {"dataset_sha256": "hash_a", "details": [{"query_id": "q2"}]}

    with pytest.raises(ValueError, match="dataset_sha256"):
        validate_same_fixture(base, cand_diff_hash)
    with pytest.raises(ValueError, match="mesmo conjunto de casos"):
        validate_same_fixture(base, cand_diff_ids)
        