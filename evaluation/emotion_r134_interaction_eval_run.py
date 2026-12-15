#!/usr/bin/env python3
"""Factorial interaction eval for R1/R3/R4 revisions (8 flag combinations, single shot).

Does not modify rules/thresholds/checkpoints. Diagnostic only — does not select a
winning combo for revalidation on the same sample. Writes under dist/emotion-v2/holdout_eval/.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor

ROOT = Path(__file__).resolve().parents[1]
EVAL_PATH = Path(__file__).with_name("emotion_r134_interaction_eval_v1.json")
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
HOLDOUT_PATH = Path(__file__).with_name("emotion_holdout_v2.json")
R1_INDEP = Path(__file__).with_name("emotion_r1_independent_eval_v1.json")
R3_INDEP = Path(__file__).with_name("emotion_r3_independent_eval_v1.json")
R4_INDEP = Path(__file__).with_name("emotion_r4_independent_eval_v1.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "r134_interaction_eval_v1_compare.json"
OUT_MD = OUT_DIR / "r134_interaction_eval_v1_compare.md"
INTEGRITY = OUT_DIR / "r134_interaction_eval_v1_integrity.json"

COMBOS = [
    ("original", "original", "original"),
    ("revised", "original", "original"),
    ("original", "revised", "original"),
    ("original", "original", "revised"),
    ("revised", "revised", "original"),
    ("revised", "original", "revised"),
    ("original", "revised", "revised"),
    ("revised", "revised", "revised"),
]

RULE_FOCUS = ("R1_hostility", "R3_grief", "R4_disgust")
PRIORITY = [
    "R1_hostility",
    "R2_positive_polarity_veto",
    "R3_grief",
    "R4_disgust",
    "R5_assessment_anxiety",
    "R6_dejection",
    "R7_negative_polarity_veto",
]
LATER = {
    "R2_positive_polarity_veto",
    "R5_assessment_anxiety",
    "R6_dejection",
    "R7_negative_polarity_veto",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _assert_novelty(cases: list[dict]) -> None:
    forbidden: set[str] = set()
    for path in (AUDIT_PATH, R1_INDEP, R3_INDEP, R4_INDEP):
        forbidden |= {c["text"].strip() for c in json.loads(path.read_text(encoding="utf-8"))["cases"]}
    holdout = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
    forbidden |= {str(i.get("text") or "").strip() for i in holdout if isinstance(i, dict)}
    texts = [c["text"].strip() for c in cases]
    assert len(texts) == len(set(texts))
    overlap = [t for t in texts if t in forbidden]
    assert not overlap, f"overlap: {overlap[:3]}"


def _combo_key(r1: str, r3: str, r4: str) -> str:
    def short(v: str) -> str:
        return "R" if v == "revised" else "O"

    return f"R1{short(r1)}_R3{short(r3)}_R4{short(r4)}"


def _run_cases(
    cases: list[dict],
    *,
    r1: str,
    r3: str,
    r4: str,
    paths,
) -> list[dict]:
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r1_revision=r1,
        r3_revision=r3,
        r4_revision=r4,
    )
    assert pred.r1_revision == r1
    assert pred.r3_revision == r3
    assert pred.r4_revision == r4
    rows = []
    for case in cases:
        out = pred.predict(case["text"])
        prov = out.emotion_provenance or {}
        heur = prov.get("heuristics") or {}
        refs = set(case.get("reference_emotions") or [])
        primary = case.get("primary_acceptable")
        final = prov.get("final", {}).get("emotion")
        raw = prov.get("raw", {}).get("emotion")
        rule_id = heur.get("rule_id")
        justified = case.get("justified_rules")
        indeterminate = bool(case.get("indeterminate")) or justified is None
        final_ok = final in refs if refs else False
        primary_ok = (primary is None) or (final == primary)
        conf_inflated = bool(
            heur.get("applied")
            and heur.get("confidence_changed")
            and float(prov.get("final", {}).get("confidence") or 0)
            > float(prov.get("raw", {}).get("confidence") or 0) + 1e-9
        )
        fp_rules = []
        fn_rules = []
        if justified is not None and not indeterminate:
            justified_set = set(justified)
            for rid in RULE_FOCUS:
                fired = rule_id == rid
                should = rid in justified_set
                # FP: this focus rule fired but was not justified.
                if fired and not should:
                    fp_rules.append(rid)
                # FN: justified and reachable (no earlier rule in the elif chain fired).
                if should and not fired:
                    blocked = (
                        rule_id in PRIORITY
                        and rid in PRIORITY
                        and PRIORITY.index(rule_id) < PRIORITY.index(rid)
                    )
                    if not blocked:
                        fn_rules.append(rid)
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "length": case.get("length"),
                "text": case["text"],
                "reference_emotions": case.get("reference_emotions"),
                "primary_acceptable": primary,
                "reference_rationale": case.get("reference_rationale"),
                "justified_rules": justified,
                "indeterminate": indeterminate,
                "raw_emotion": raw,
                "raw_confidence": prov.get("raw", {}).get("confidence"),
                "final_emotion": final,
                "final_confidence": prov.get("final", {}).get("confidence"),
                "rule_id": rule_id,
                "rule_variant": heur.get("rule_variant"),
                "triggers_matched": heur.get("triggers_matched") or [],
                "label_changed": heur.get("label_changed"),
                "confidence_changed": heur.get("confidence_changed"),
                "confidence_inflated": conf_inflated,
                "schema_version": prov.get("schema_version"),
                "model_source": prov.get("model_source"),
                "model_profile": prov.get("model_profile"),
                "final_in_reference": final_ok,
                "primary_acceptable_hit": primary_ok if primary else None,
                "raw_in_reference": raw in refs if refs else False,
                "label_changed_without_raw_change": bool(heur.get("label_changed")) and raw != final,
                "fp_focus_rules": fp_rules,
                "fn_focus_rules": fn_rules,
                "r1": r1,
                "r3": r3,
                "r4": r4,
            }
        )
    return rows


def _metrics(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r["indeterminate"]]
    by_rule_fp = Counter()
    by_rule_fn = Counter()
    for r in scored:
        for rid in r["fp_focus_rules"]:
            by_rule_fp[rid] += 1
        for rid in r["fn_focus_rules"]:
            by_rule_fn[rid] += 1
    firings = Counter(r["rule_id"] for r in rows if r["rule_id"])
    variants = Counter(r["rule_variant"] for r in rows if r["rule_variant"])
    by_len = defaultdict(lambda: {"n": 0, "final_hit": 0})
    for r in scored:
        b = by_len[r.get("length") or "unknown"]
        b["n"] += 1
        b["final_hit"] += int(r["final_in_reference"])
    # per-rule precision/recall among scored with justified_rules
    rule_stats = {}
    for rid in RULE_FOCUS:
        tp = sum(1 for r in scored if r["rule_id"] == rid and rid in set(r["justified_rules"] or []))
        fp = by_rule_fp[rid]
        fn = by_rule_fn[rid]
        prec = tp / (tp + fp) if (tp + fp) else None
        rec = tp / (tp + fn) if (tp + fn) else None
        rule_stats[rid] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "firings": firings.get(rid, 0),
            "precision": None if prec is None else round(prec, 4),
            "recall": None if rec is None else round(rec, 4),
        }
    return {
        "n_total": len(rows),
        "n_scored": len(scored),
        "n_indeterminate": sum(1 for r in rows if r["indeterminate"]),
        "final_in_reference": sum(1 for r in rows if r["final_in_reference"]),
        "final_in_reference_scored": sum(1 for r in scored if r["final_in_reference"]),
        "primary_acceptable_hits": sum(
            1 for r in scored if r["primary_acceptable"] and r["primary_acceptable_hit"]
        ),
        "primary_acceptable_n": sum(1 for r in scored if r["primary_acceptable"]),
        "confidence_inflated": sum(1 for r in rows if r["confidence_inflated"]),
        "label_changed": sum(1 for r in rows if r["label_changed"]),
        "raw_ne_final": sum(1 for r in rows if r["raw_emotion"] != r["final_emotion"]),
        "firings": dict(firings),
        "rule_variants": dict(variants),
        "fp_by_rule": dict(by_rule_fp),
        "fn_by_rule": dict(by_rule_fn),
        "rule_stats": rule_stats,
        "by_length": dict(by_len),
        "by_category_final_hit": {
            cat: {
                "n": sum(1 for r in rows if r["category"] == cat),
                "final_hit": sum(1 for r in rows if r["category"] == cat and r["final_in_reference"]),
                "top_rules": dict(
                    Counter(r["rule_id"] for r in rows if r["category"] == cat and r["rule_id"]).most_common(3)
                ),
            }
            for cat in sorted({r["category"] for r in rows})
        },
        "provenance_ok": all(
            r.get("schema_version") == 1 and r.get("model_source") == "baseline_tfidf" for r in rows
        ),
    }


def _interactions(baseline_rows: list[dict], other_rows: list[dict], other_key: str) -> list[dict]:
    """Compare a combo against all-original for chain / final emotion shifts."""
    by_b = {r["id"]: r for r in baseline_rows}
    out = []
    for r in other_rows:
        b = by_b[r["id"]]
        if b["rule_id"] == r["rule_id"] and b["final_emotion"] == r["final_emotion"]:
            continue
        tag = "other"
        if b["rule_id"] == "R1_hostility" and r["rule_id"] == "R3_grief":
            tag = "R1_release_to_R3"
        elif b["rule_id"] == "R1_hostility" and r["rule_id"] == "R4_disgust":
            tag = "R1_release_to_R4"
        elif b["rule_id"] == "R3_grief" and r["rule_id"] == "R4_disgust":
            tag = "R3_release_to_R4"
        elif b["rule_id"] == "R1_hostility" and r["rule_id"] in LATER:
            tag = "R1_release_to_later"
        elif b["rule_id"] == "R3_grief" and r["rule_id"] in LATER:
            tag = "R3_release_to_later"
        elif b["rule_id"] == "R4_disgust" and r["rule_id"] in LATER:
            tag = "R4_release_to_later"
        elif b["rule_id"] in RULE_FOCUS and r["rule_id"] is None:
            tag = "focus_rule_abstain_to_network"
        elif b["final_emotion"] != r["final_emotion"] and b["raw_emotion"] == r["raw_emotion"]:
            tag = "final_changed_same_raw"
        out.append(
            {
                "id": r["id"],
                "category": r["category"],
                "combo": other_key,
                "tag": tag,
                "baseline_rule": b["rule_id"],
                "baseline_final": b["final_emotion"],
                "other_rule": r["rule_id"],
                "other_variant": r["rule_variant"],
                "other_final": r["final_emotion"],
                "raw": r["raw_emotion"],
                "text": r["text"][:120],
            }
        )
    return out


def _diagnostic_audit(paths) -> dict:
    """Light diagnostic on frozen 49-case audit (not independent evidence)."""
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))["cases"]
    results = {}
    for r1, r3, r4 in (("original", "original", "original"), ("revised", "revised", "revised")):
        key = _combo_key(r1, r3, r4)
        pred = EmotionDiaryPredictor(
            model_path=paths.model_path,
            allow_contingency_fallback=False,
            model_profile=paths.selected,
            validate_pipeline=True,
            r1_revision=r1,
            r3_revision=r3,
            r4_revision=r4,
        )
        firings = Counter()
        for case in audit:
            out = pred.predict(case["text"])
            rid = (out.emotion_provenance or {}).get("heuristics", {}).get("rule_id")
            if rid:
                firings[rid] += 1
        results[key] = dict(firings)
    return {"note": "Diagnostic only on audit_v1; not independent.", "firings": results}


def main() -> None:
    payload = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) == 80
    assert payload.get("label_frozen_before_inference") is True
    _assert_novelty(cases)

    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    integrity = {
        "emotion_predictor_py": _sha256_file(ROOT / "models" / "emotion_predictor.py"),
        "emotion_tfidf": _sha256_file(paths.model_path),
        "theme_mlp": _sha256_file(ROOT / "dist" / "theme-v2" / "balanced" / "best_theme_mlp.pt"),
        "theme_embedder": _sha256_file(
            ROOT / "dist" / "theme-v2" / "balanced" / "theme_embedder.joblib"
        ),
        "eval_set": _sha256_file(EVAL_PATH),
        "prior_r1_independent": _sha256_file(OUT_DIR / "r1_independent_eval_v1_compare.json"),
        "prior_r3_independent": _sha256_file(OUT_DIR / "r3_independent_eval_v1_compare.json"),
        "prior_r4_independent": _sha256_file(OUT_DIR / "r4_independent_eval_v1_compare.json"),
        "prior_dev_audit": _sha256_file(OUT_DIR / "heuristic_audit_v1_results.json"),
        "defaults_remain_original": True,
        "no_code_change_during_eval": True,
        "no_3011_restart": True,
        "priority_order": [
            "R1_hostility",
            "R2_positive_polarity_veto",
            "R3_grief",
            "R4_disgust",
            "R5_assessment_anxiety",
            "R6_dejection",
            "R7_negative_polarity_veto",
        ],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    INTEGRITY.write_text(json.dumps(integrity, indent=2) + "\n", encoding="utf-8")

    combo_rows: dict[str, list[dict]] = {}
    combo_metrics: dict[str, dict] = {}
    for r1, r3, r4 in COMBOS:
        key = _combo_key(r1, r3, r4)
        rows = _run_cases(cases, r1=r1, r3=r3, r4=r4, paths=paths)
        combo_rows[key] = rows
        combo_metrics[key] = _metrics(rows)

    baseline_key = "R1O_R3O_R4O"
    all_revised_key = "R1R_R3R_R4R"
    interactions = []
    for key, rows in combo_rows.items():
        if key == baseline_key:
            continue
        interactions.extend(_interactions(combo_rows[baseline_key], rows, key))

    # Focus: all-revised vs all-original interaction tags
    vs_all = [i for i in interactions if i["combo"] == all_revised_key]
    tag_counts = Counter(i["tag"] for i in vs_all)

    # Final emotion table (id x combo)
    final_table = []
    for case in cases:
        cid = case["id"]
        entry = {"id": cid, "category": case["category"], "refs": case["reference_emotions"]}
        for key, rows in combo_rows.items():
            row = next(r for r in rows if r["id"] == cid)
            entry[key] = {
                "final": row["final_emotion"],
                "rule": row["rule_id"],
                "variant": row["rule_variant"],
            }
        final_table.append(entry)

    diagnostic = _diagnostic_audit(paths)

    report = {
        "eval_set": str(EVAL_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "integrity": integrity,
        "combo_order": [_combo_key(*c) for c in COMBOS],
        "metrics_by_combo": combo_metrics,
        "interactions_vs_all_original": interactions,
        "interactions_all_revised_vs_original": vs_all,
        "interaction_tag_counts_all_revised": dict(tag_counts),
        "final_table": final_table,
        "rows_by_combo": {k: v for k, v in combo_rows.items()},
        "diagnostic_audit_v1": diagnostic,
        "recommendation_inputs": {
            "all_revised_final_hit_scored": combo_metrics[all_revised_key]["final_in_reference_scored"],
            "all_original_final_hit_scored": combo_metrics[baseline_key]["final_in_reference_scored"],
            "all_revised_fp_r1": combo_metrics[all_revised_key]["fp_by_rule"].get("R1_hostility", 0),
            "all_revised_fp_r3": combo_metrics[all_revised_key]["fp_by_rule"].get("R3_grief", 0),
            "all_revised_fp_r4": combo_metrics[all_revised_key]["fp_by_rule"].get("R4_disgust", 0),
            "all_original_fp_r1": combo_metrics[baseline_key]["fp_by_rule"].get("R1_hostility", 0),
            "all_original_fp_r3": combo_metrics[baseline_key]["fp_by_rule"].get("R3_grief", 0),
            "all_original_fp_r4": combo_metrics[baseline_key]["fp_by_rule"].get("R4_disgust", 0),
            "provenance_ok_all_revised": combo_metrics[all_revised_key]["provenance_ok"],
            "note": "Diagnostic factorial; do not treat this sample as final validation of a selected winner.",
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# R1/R3/R4 interaction factorial eval v1",
        "",
        f"- Cases: {len(cases)} (independent interaction set)",
        f"- Combos: {len(COMBOS)}",
        "",
        "## Metrics (final∈ref scored)",
        "",
    ]
    for key in report["combo_order"]:
        m = combo_metrics[key]
        lines.append(
            f"- {key}: final_hit_scored={m['final_in_reference_scored']}/{m['n_scored']} "
            f"fp R1/R3/R4={m['fp_by_rule'].get('R1_hostility',0)}/"
            f"{m['fp_by_rule'].get('R3_grief',0)}/{m['fp_by_rule'].get('R4_disgust',0)} "
            f"fn R1/R3/R4={m['fn_by_rule'].get('R1_hostility',0)}/"
            f"{m['fn_by_rule'].get('R3_grief',0)}/{m['fn_by_rule'].get('R4_disgust',0)} "
            f"inflated={m['confidence_inflated']}"
        )
    lines.extend(["", "## All-revised vs all-original interaction tags", ""])
    for tag, n in sorted(tag_counts.items(), key=lambda x: (-x[1], x[0])):
        lines.append(f"- {tag}: {n}")
    lines.extend(["", "## Notable chain releases (all-revised)", ""])
    for item in vs_all:
        if item["tag"].startswith("R1_release") or item["tag"].startswith("R3_release") or item["tag"].startswith("R4_release"):
            lines.append(
                f"- {item['id']} {item['tag']}: {item['baseline_rule']}/{item['baseline_final']} → "
                f"{item['other_rule']}/{item['other_final']}"
            )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary = {
        "wrote": str(OUT_JSON),
        "metrics_by_combo": {
            k: {
                "final_hit_scored": combo_metrics[k]["final_in_reference_scored"],
                "fp": combo_metrics[k]["fp_by_rule"],
                "fn": combo_metrics[k]["fn_by_rule"],
                "firings": combo_metrics[k]["firings"],
                "rule_stats": combo_metrics[k]["rule_stats"],
                "confidence_inflated": combo_metrics[k]["confidence_inflated"],
                "provenance_ok": combo_metrics[k]["provenance_ok"],
            }
            for k in report["combo_order"]
        },
        "interaction_tag_counts_all_revised": dict(tag_counts),
        "recommendation_inputs": report["recommendation_inputs"],
        "diagnostic_audit": diagnostic,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
