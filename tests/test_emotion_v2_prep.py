"""Testes da preparação Emotion-v2 (sem treinar)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data.emotion_v2_audit import audit_ekman_mapping
from data.emotion_v2_sources import assert_download_allowed, get_source, provenance_report
from data.fetch_goemotions import EKMAN_LABELS
from data.prepare_emotion_v2 import (
    HOLDOUT_PATH,
    PREPARED_DIR,
    assign_primary,
    assert_holdout_disjoint,
    build_synthetic_corpus,
    deduplicate_multilabel,
    drop_invalid_rows,
    prepare_emotion_v2,
    validate_multihot_row,
)

ROOT = Path(__file__).resolve().parents[1]


def test_license_gate_blocks_unlicensed_source():
    with pytest.raises(PermissionError):
        assert_download_allowed("unlicensed_unknown")
    src = assert_download_allowed("equilibrium_ptbr")
    assert src.license_spdx == "Apache-2.0"


def test_provenance_report_lists_three_external_sources():
    report = provenance_report()
    assert "equilibrium_ptbr" in report["sources"]
    assert "antoniomenezes_ptbr" in report["sources"]
    assert "goemotions_en" in report["sources"]
    assert report["decision"]["chosen_source"] == "equilibrium_ptbr"


def test_mapping_audit_covers_all_28_and_flags_nojinho_thin():
    audit = audit_ekman_mapping()
    assert audit["unmapped_fine_labels"] == []
    assert audit["per_ekman_class"]["nojo"]["n_fine_labels"] == 1
    assert audit["per_ekman_class"]["alegria"]["n_fine_labels"] == 12
    assert audit["taxonomy_unchanged"] is True


def test_validate_labels_and_multihot():
    ok = {"text": "ok", "medo": 0, "tristeza": 1, "raiva": 0, "nojo": 0, "surpresa": 0, "alegria": 0, "neutro": 0}
    assert validate_multihot_row(ok) == []
    bad = {"text": "", "medo": 2, "tristeza": 0, "raiva": 0, "nojo": 0, "surpresa": 0, "alegria": 0, "neutro": 0}
    errs = validate_multihot_row(bad)
    assert "empty_text" in errs
    assert any(e.startswith("invalid_label") for e in errs)


def test_neutral_dropped_when_mixed_in_dedup():
    rows = [
        {
            "id": "1",
            "text": "Mesmo texto",
            "medo": 0,
            "tristeza": 1,
            "raiva": 0,
            "nojo": 0,
            "surpresa": 0,
            "alegria": 0,
            "neutro": 1,
        },
        {
            "id": "2",
            "text": "Mesmo texto",
            "medo": 0,
            "tristeza": 0,
            "raiva": 0,
            "nojo": 0,
            "surpresa": 0,
            "alegria": 1,
            "neutro": 0,
        },
    ]
    kept, report = deduplicate_multilabel(rows)
    assert report["kept_n"] == 1
    assert kept[0]["tristeza"] == 1 and kept[0]["alegria"] == 1
    assert kept[0]["neutro"] == 0
    assert report["label_conflicts_n"] == 1


def test_primary_priority_clinical():
    row = {l: 0 for l in EKMAN_LABELS}
    row["alegria"] = 1
    row["medo"] = 1
    assert assign_primary(row) == "medo"


def test_holdout_exists_and_is_frozen_shape():
    assert HOLDOUT_PATH.exists()
    rows = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
    assert 60 <= len(rows) <= 100
    labels_seen = set()
    for row in rows:
        assert row["source"] == "synthetic_fictional_holdout_v2"
        assert row["selection_forbidden"] is True
        assert "text" in row and "labels" in row and "rationale" in row
        labels_seen.update(row["labels"])
    for needed in EKMAN_LABELS:
        assert needed in labels_seen


def test_prepare_synthetic_deterministic_and_holdout_disjoint(tmp_path):
    out1 = tmp_path / "a"
    out2 = tmp_path / "b"
    s1 = prepare_emotion_v2(mode="synthetic", seed=42, output_dir=out1, holdout_path=HOLDOUT_PATH)
    s2 = prepare_emotion_v2(mode="synthetic", seed=42, output_dir=out2, holdout_path=HOLDOUT_PATH)
    assert s1["total_n"] == s2["total_n"]
    assert s1["csv_sha256"] == s2["csv_sha256"]
    assert (out1 / "split_manifest.json").exists()
    assert (out1 / "provenance_report.json").exists()
    assert (out1 / "comparison_plan.json").exists()
    train = (out1 / "train.csv").read_text(encoding="utf-8")
    holdout = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
    for item in holdout:
        assert item["text"] not in train


def test_assert_holdout_disjoint_detects_leak():
    hold = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
    leak_text = hold[0]["text"]
    rows = build_synthetic_corpus(seed=0)[:3]
    rows[0]["text"] = leak_text
    rows[0]["text_hash"] = __import__("data.prepare_emotion_v2", fromlist=["_text_hash"])._text_hash(leak_text)
    with pytest.raises(ValueError, match="Holdout vazou"):
        assert_holdout_disjoint(rows, HOLDOUT_PATH)


def test_drop_invalid_rows():
    rows = [
        {**{l: 0 for l in EKMAN_LABELS}, "id": "x", "text": "ok", "tristeza": 1},
        {**{l: 0 for l in EKMAN_LABELS}, "id": "y", "text": ""},
    ]
    kept, report = drop_invalid_rows(rows)
    assert len(kept) == 1
    assert report["rejected_n"] == 1


def test_get_source_unknown():
    with pytest.raises(KeyError):
        get_source("nope")
