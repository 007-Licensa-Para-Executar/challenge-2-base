#!/usr/bin/env python3
"""Compare original vs revised R4 on the frozen 49-case heuristic audit.

Does not rewrite the audit battery. Writes a side-by-side report under
dist/emotion-v2/holdout_eval/. Leaves heuristic_audit_v1_results.json untouched.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from evaluation.emotion_heuristic_audit_run import FOCUS, _fp_fn, _judge
from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor
from models.emotion_taxonomy import strip_accents_text

ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "heuristic_audit_v1_r4_revision_compare.json"
OUT_MD = OUT_DIR / "heuristic_audit_v1_r4_revision_compare.md"


def _run_variant(cases: list[dict], *, r4_revision: str, paths) -> tuple[list[dict], dict]:
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r4_revision=r4_revision,
    )
    rows: list[dict] = []
    for case in cases:
        out = pred.predict(case["text"])
        prov = out.emotion_provenance or {}
        heur = prov.get("heuristics") or {}
        rule_id = heur.get("rule_id")
        raw_emotion = prov.get("raw", {}).get("emotion")
        judgment = _judge(
            case,
            rule_id,
            raw_emotion=str(raw_emotion or ""),
            label_changed=bool(heur.get("label_changed")),
        )
        fp, fn = _fp_fn(case, rule_id, raw_emotion=str(raw_emotion or ""))
        conf_inflated = bool(
            heur.get("applied")
            and heur.get("confidence_changed")
            and float(prov.get("final", {}).get("confidence") or 0)
            > float(prov.get("raw", {}).get("confidence") or 0) + 1e-9
            and rule_id
            in {
                "R1_hostility",
                "R3_grief",
                "R4_disgust",
                "R5_assessment_anxiety",
                "R6_dejection",
            }
        )
        rows.append(
            {
                "id": case["id"],
                "focus_rule": case["focus_rule"],
                "category": case["category"],
                "text": case["text"],
                "reference_emotions": case["reference_emotions"],
                "expected_rule_should_fire": case["expected_rule_should_fire"],
                "raw_emotion": raw_emotion,
                "raw_confidence": prov.get("raw", {}).get("confidence"),
                "final_emotion": prov.get("final", {}).get("emotion"),
                "final_confidence": prov.get("final", {}).get("confidence"),
                "rule_id": rule_id,
                "rule_variant": heur.get("rule_variant"),
                "triggers_matched": heur.get("triggers_matched") or [],
                "label_changed": heur.get("label_changed"),
                "confidence_changed": heur.get("confidence_changed"),
                "heuristics_applied": heur.get("applied"),
                "judgment": judgment,
                "false_positive_focus": fp,
                "false_negative_focus": fn,
                "confidence_inflated": conf_inflated,
                "final_in_reference": prov.get("final", {}).get("emotion")
                in set(case["reference_emotions"]),
                "normalized_preview": strip_accents_text(case["text"])[:80],
                "r4_revision": pred.r4_revision,
            }
        )

    by_focus: dict[str, list] = defaultdict(list)
    for row in rows:
        by_focus[row["focus_rule"]].append(row)

    metrics = {}
    for focus in FOCUS:
        subset = by_focus.get(focus, [])
        fired = [r for r in subset if r["rule_id"] == focus]
        metrics[focus] = {
            "n_cases": len(subset),
            "firings": len(fired),
            "adequate": sum(1 for r in subset if r["judgment"] == "adequate"),
            "inadequate": sum(1 for r in subset if r["judgment"] == "inadequate"),
            "indeterminate": sum(1 for r in subset if r["judgment"] == "indeterminate"),
            "false_positives": sum(1 for r in subset if r["false_positive_focus"]),
            "false_negatives": sum(1 for r in subset if r["false_negative_focus"]),
            "final_hit_reference": sum(1 for r in subset if r["final_in_reference"]),
            "confidence_inflated": sum(1 for r in subset if r["confidence_inflated"]),
            "categories": dict(Counter(r["category"] for r in subset)),
        }
    return rows, metrics


def main() -> None:
    payload = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})

    original_rows, original_metrics = _run_variant(cases, r4_revision="original", paths=paths)
    revised_rows, revised_metrics = _run_variant(cases, r4_revision="revised", paths=paths)

    by_id_orig = {r["id"]: r for r in original_rows}
    by_id_rev = {r["id"]: r for r in revised_rows}

    r4_ids = [c["id"] for c in cases if c["focus_rule"] == "R4_disgust"]
    deltas = []
    for cid in r4_ids:
        a = by_id_orig[cid]
        b = by_id_rev[cid]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or a["false_positive_focus"] != b["false_positive_focus"]
            or a["false_negative_focus"] != b["false_negative_focus"]
        ):
            deltas.append(
                {
                    "id": cid,
                    "category": a["category"],
                    "text": a["text"],
                    "original": {
                        "rule_id": a["rule_id"],
                        "final_emotion": a["final_emotion"],
                        "triggers": [t.get("trigger") for t in a["triggers_matched"]],
                        "fp": a["false_positive_focus"],
                        "fn": a["false_negative_focus"],
                        "final_in_reference": a["final_in_reference"],
                    },
                    "revised": {
                        "rule_id": b["rule_id"],
                        "final_emotion": b["final_emotion"],
                        "triggers": [t.get("trigger") for t in b["triggers_matched"]],
                        "fp": b["false_positive_focus"],
                        "fn": b["false_negative_focus"],
                        "final_in_reference": b["final_in_reference"],
                        "rule_variant": b["rule_variant"],
                    },
                }
            )

    # Non-R4 focus rows must be identical (R1/R3/R7 characterization).
    non_r4_drift = []
    for cid, a in by_id_orig.items():
        if a["focus_rule"] == "R4_disgust":
            continue
        b = by_id_rev[cid]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or abs(float(a["final_confidence"] or 0) - float(b["final_confidence"] or 0)) > 1e-9
        ):
            non_r4_drift.append(cid)

    report = {
        "audit_set": str(AUDIT_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "n_cases": len(cases),
        "original": {"metrics_by_focus_rule": original_metrics, "rows": original_rows},
        "revised": {"metrics_by_focus_rule": revised_metrics, "rows": revised_rows},
        "r4_deltas": deltas,
        "non_r4_focus_drift_ids": non_r4_drift,
        "acceptance": {
            "r4_fp_original": original_metrics["R4_disgust"]["false_positives"],
            "r4_fp_revised": revised_metrics["R4_disgust"]["false_positives"],
            "r4_fn_original": original_metrics["R4_disgust"]["false_negatives"],
            "r4_fn_revised": revised_metrics["R4_disgust"]["false_negatives"],
            "r4_final_hit_original": original_metrics["R4_disgust"]["final_hit_reference"],
            "r4_final_hit_revised": revised_metrics["R4_disgust"]["final_hit_reference"],
            "fp_reduced": revised_metrics["R4_disgust"]["false_positives"]
            < original_metrics["R4_disgust"]["false_positives"],
            "fn_not_increased": revised_metrics["R4_disgust"]["false_negatives"]
            <= original_metrics["R4_disgust"]["false_negatives"],
            "non_r4_unchanged": len(non_r4_drift) == 0,
        },
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# R4 revision compare (frozen audit v1)",
        "",
        f"- Cases: {len(cases)}",
        f"- Model: baseline_tfidf / {paths.selected}",
        "- Flag: `EMOTION_R4_REVISION` / `r4_revision` constructor arg",
        "",
        "## R4 metrics",
        "",
        (f"- FP original → revised: {original_metrics['R4_disgust']['false_positives']} → "
        f"{revised_metrics['R4_disgust']['false_positives']}"),
        (f"- FN original → revised: {original_metrics['R4_disgust']['false_negatives']} → "
        f"{revised_metrics['R4_disgust']['false_negatives']}"),
        (f"- Final-in-reference original → revised: "
        f"{original_metrics['R4_disgust']['final_hit_reference']} → "
        f"{revised_metrics['R4_disgust']['final_hit_reference']}"),
        f"- Non-R4 focus drift: {len(non_r4_drift)}",
        "",
        "## R4 case deltas",
        "",
    ]
    if not deltas:
        lines.append("(none)")
    for d in deltas:
        lines.append(
            f"- {d['id']} ({d['category']}): "
            f"orig rule={d['original']['rule_id']} final={d['original']['final_emotion']} "
            f"fp={d['original']['fp']} → "
            f"rev rule={d['revised']['rule_id']} final={d['revised']['final_emotion']} "
            f"fp={d['revised']['fp']} trigs={d['revised']['triggers']}"
        )
        lines.append(f"  {d['text']}")
    lines.append("")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(OUT_JSON),
                "acceptance": report["acceptance"],
                "r4_delta_ids": [d["id"] for d in deltas],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
