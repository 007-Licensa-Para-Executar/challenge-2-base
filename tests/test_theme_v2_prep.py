"""Testes da preparação theme-v2 (sem treinar a MLP)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from data.prepare_theme_v2 import (
    SHORT_MAX_CHARS,
    assert_holdout_disjoint,
    audit_real_labels,
    deduplicate_rows,
    filter_real_rows,
    prepare_theme_v2,
)
from data.synthetic_v2 import generate_synthetic_dataset_v2, length_overlap_report
from data.taxonomy import CLASSES, SAFEGUARD_CLASS

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "evaluation" / "theme_holdout_v2.json"
SYN_V1 = ROOT / "data" / "synthetic" / "synthetic_diaries.json"


def test_filter_real_rows_keeps_forca_ge_2():
    rows = [
        {"id": "a", "texto": "texto um", "macro_tema": "fisico", "forca_regra": 2, "revisar_manual": False, "group_id": "g1"},
        {"id": "b", "texto": "texto dois", "macro_tema": "fisico", "forca_regra": 1, "revisar_manual": True, "group_id": "g2"},
        {"id": "c", "texto": "texto tres", "macro_tema": "vinculos", "forca_regra": 3, "revisar_manual": False, "group_id": "g3"},
    ]
    included, summary = filter_real_rows(rows, min_forca=2)
    assert summary["included_n"] == 2
    assert summary["excluded_n"] == 1
    assert {r["id"] for r in included} == {"a", "c"}
    assert "heuristic" in summary["reference_status"]


def test_deduplicate_and_label_conflicts():
    rows = [
        {
            "id": "1",
            "texto": "Mesmo texto",
            "macro_tema": "outros",
            "source_kind": "synthetic_v2",
            "text_hash": "h1",
            "char_count": 11,
            "group_id": "g",
        },
        {
            "id": "2",
            "texto": "Mesmo texto",
            "macro_tema": "outros",
            "source_kind": "real_heuristic",
            "text_hash": "h1",
            "char_count": 11,
            "group_id": "g",
        },
        {
            "id": "3",
            "texto": "Conflito",
            "macro_tema": "fisico",
            "source_kind": "synthetic_v2",
            "text_hash": "h2",
            "char_count": 8,
            "group_id": "g2",
        },
        {
            "id": "4",
            "texto": "Conflito",
            "macro_tema": "desempenho",
            "source_kind": "real_heuristic",
            "text_hash": "h2",
            "char_count": 8,
            "group_id": "g2",
        },
    ]
    kept, report = deduplicate_rows(rows)
    assert report["kept_n"] == 1
    assert kept[0]["id"] == "2"  # prefer real
    assert report["dropped_label_conflicts"] == 2


def test_synthetic_v2_length_overlap_and_determinism(tmp_path):
    out1 = tmp_path / "a.json"
    out2 = tmp_path / "b.json"
    rows1 = generate_synthetic_dataset_v2(output_path=out1, seed=42)
    rows2 = generate_synthetic_dataset_v2(output_path=out2, seed=42)
    assert [r["texto"] for r in rows1] == [r["texto"] for r in rows2]
    assert len(rows1) == 5 * 40 + 80  # 20+20 clínicos ×5 + 40+40 outros
    report = length_overlap_report(rows1, short_max=SHORT_MAX_CHARS)
    for cls in CLASSES:
        if cls == SAFEGUARD_CLASS:
            assert report[cls]["long_share"] >= 0.25
        else:
            assert report[cls]["short_share"] >= 0.25
    # Sem intros globais clássicas da v1
    joined = " ".join(r["texto"] for r in rows1)
    assert "Preciso desabafar isso antes de tentar dormir" not in joined
    assert "Escrevendo aqui só pra tirar esse peso do peito" not in joined


def test_holdout_schema_and_coverage():
    rows = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    assert 40 <= len(rows) <= 60
    by_class = {c: 0 for c in CLASSES}
    bins = {"short": 0, "long": 0}
    for row in rows:
        assert row["macro_tema"] in CLASSES
        assert row["length_bin"] in bins
        assert row["id"].startswith("hold_v2_")
        assert len(row["texto"].strip()) >= 20
        by_class[row["macro_tema"]] += 1
        bins[row["length_bin"]] += 1
    assert all(n >= 4 for n in by_class.values())
    assert bins["short"] >= 10 and bins["long"] >= 10
    assert any(r.get("ambiguity") == "ambiguous" for r in rows)


def test_holdout_disjoint_from_prepared_corpus(tmp_path):
    # Corpus artificial sem overlap
    corpus = [
        {
            "id": "corp_1",
            "texto": "texto exclusivo do corpus de treino xyz",
            "macro_tema": "outros",
            "text_hash": "aaa",
            "group_id": "g",
            "source_kind": "synthetic_v2",
            "char_count": 10,
        }
    ]
    result = assert_holdout_disjoint(corpus, HOLDOUT)
    assert result["status"] == "ok"
    assert result["overlap_n"] == 0

    # Força overlap
    hold = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    bad = {
        **corpus[0],
        "id": "overlap",
        "texto": hold[0]["texto"],
        "text_hash": re.sub(r"\s+", " ", hold[0]["texto"].strip().lower()),
    }
    # text_hash precisa ser o hash real usado pela função
    from data.prepare_theme_v2 import _text_hash

    bad["text_hash"] = _text_hash(hold[0]["texto"])
    with pytest.raises(ValueError, match="Holdout vaza"):
        assert_holdout_disjoint([bad], HOLDOUT)


def test_prepare_theme_v2_end_to_end_without_training(tmp_path):
    if not (ROOT / "data" / "real_diaries.json").exists():
        pytest.skip("real_diaries.json ausente")
    syn_v1_mtime = SYN_V1.stat().st_mtime_ns if SYN_V1.exists() else None
    prepared = tmp_path / "prepared"
    # Gera sintético dentro do tmp para não depender de estado prévio do workspace
    from data import prepare_theme_v2 as prep

    original_syn = prep.SYN_V2_PATH
    prep.SYN_V2_PATH = tmp_path / "synthetic_diaries_v2.json"
    try:
        stats = prepare_theme_v2(
            regenerate_synth=True,
            include_boundary=True,
            seed=42,
            prepared_dir=prepared,
        )
    finally:
        prep.SYN_V2_PATH = original_syn

    assert (prepared / "corpus.json").exists()
    assert (prepared / "train.json").exists()
    assert (prepared / "validation.json").exists()
    assert (prepared / "test.json").exists()
    assert (prepared / "audit_real_labels.json").exists()
    assert (prepared / "stats.json").exists()
    assert stats["real_filter"]["included_n"] >= 300
    assert stats["corpus"]["n"] == (
        len(json.loads((prepared / "train.json").read_text(encoding="utf-8")))
        + len(json.loads((prepared / "validation.json").read_text(encoding="utf-8")))
        + len(json.loads((prepared / "test.json").read_text(encoding="utf-8")))
    )
    assert stats["artifact_policy"]["v1_dist_untouched"] is True
    assert "validação" in stats["artifact_policy"]["selection_policy"].lower() or "validacao" in stats[
        "artifact_policy"
    ]["selection_policy"].lower() or "validation" in stats["artifact_policy"]["selection_policy"].lower()
    if syn_v1_mtime is not None:
        assert SYN_V1.stat().st_mtime_ns == syn_v1_mtime

    audit = json.loads((prepared / "audit_real_labels.json").read_text(encoding="utf-8"))
    assert "full_recompute_conflicts_n" in audit
    assert "heuristic" in audit["reference_status"]


def test_audit_real_labels_runs_on_tiny_set():
    rows = [
        {
            "id": "real_x",
            "texto": "Meu chefe cobrou a meta e a prova da faculdade me preocupa.",
            "macro_tema": "desempenho",
            "forca_regra": 2,
        }
    ]
    report = audit_real_labels(rows, sample_per_class=1, seed=0)
    assert report["sampled_n"] >= 1
    assert "note" in report
