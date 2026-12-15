#!/usr/bin/env python3
"""Run independent heuristic audit (R1/R3/R4/R7) against Emotion-v2 TF-IDF.

Does not modify rules. Writes JSON report under dist/emotion-v2/holdout_eval/.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor, resolve_r4_revision
from models.emotion_taxonomy import strip_accents_text

ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "heuristic_audit_v1_results.json"
OUT_MD = OUT_DIR / "heuristic_audit_v1_summary.md"

FOCUS = ("R1_hostility", "R3_grief", "R4_disgust", "R7_negative_polarity_veto")


def _judge(case: dict, rule_id: str | None, *, raw_emotion: str, label_changed: bool) -> str:
    """adequate | inadequate | indeterminate for the heuristic intervention decision."""
    should = bool(case["expected_rule_should_fire"])
    focus = case["focus_rule"]
    fired_focus = rule_id == focus
    fired_other = rule_id is not None and rule_id != focus
    refs = set(case["reference_emotions"])
    network_ok = raw_emotion in refs

    if should and fired_focus:
        return "adequate"
    if (not should) and rule_id is None:
        return "adequate"
    if (not should) and fired_focus:
        return "inadequate"
    if should and rule_id is None:
        # Miss only matters when the network also missed the reference set.
        return "indeterminate" if network_ok else "inadequate"
    if fired_other:
        if not should:
            return "inadequate"
        return "indeterminate"
    if should and fired_focus and not label_changed:
        return "adequate"
    return "indeterminate"


def _fp_fn(case: dict, rule_id: str | None, *, raw_emotion: str) -> tuple[bool, bool]:
    """False positive / false negative relative to focus rule expectation."""
    should = bool(case["expected_rule_should_fire"])
    focus = case["focus_rule"]
    fired_focus = rule_id == focus
    refs = set(case["reference_emotions"])
    fp = (not should) and fired_focus
    # FN: intervention was warranted and missing, and the network did not already land in reference.
    fn = should and (not fired_focus) and (raw_emotion not in refs)
    return fp, fn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--r4-revision",
        default=None,
        help="original|revised (default: env EMOTION_R4_REVISION or original). "
        "Does not overwrite the frozen baseline report unless --out is set.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional output JSON path. Default keeps heuristic_audit_v1_results.json "
        "only when running the original R4 path.",
    )
    args = parser.parse_args()
    r4_revision = resolve_r4_revision(args.r4_revision)

    payload = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r4_revision=r4_revision,
    )

    rows = []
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
            and rule_id in {"R1_hostility", "R3_grief", "R4_disgust", "R5_assessment_anxiety", "R6_dejection"}
        )
        rows.append(
            {
                "id": case["id"],
                "focus_rule": case["focus_rule"],
                "category": case["category"],
                "text": case["text"],
                "reference_emotions": case["reference_emotions"],
                "reference_rationale": case["reference_rationale"],
                "expected_rule_should_fire": case["expected_rule_should_fire"],
                "raw_emotion": raw_emotion,
                "raw_confidence": prov.get("raw", {}).get("confidence"),
                "final_emotion": prov.get("final", {}).get("emotion"),
                "final_confidence": prov.get("final", {}).get("confidence"),
                "divertidamente": out.primary_emotion,
                "rule_id": rule_id,
                "triggers_matched": heur.get("triggers_matched") or [],
                "polarity_score_used": heur.get("polarity_score_used"),
                "label_changed": heur.get("label_changed"),
                "confidence_changed": heur.get("confidence_changed"),
                "heuristics_applied": heur.get("applied"),
                "judgment": judgment,
                "false_positive_focus": fp,
                "false_negative_focus": fn,
                "confidence_inflated": conf_inflated,
                "network_in_reference": raw_emotion in set(case["reference_emotions"]),
                "final_in_reference": prov.get("final", {}).get("emotion")
                in set(case["reference_emotions"])
                or (
                    prov.get("final", {}).get("emotion") == "nojo"
                    and "nojo" in case["reference_emotions"]
                ),
                "normalized_preview": strip_accents_text(case["text"])[:80],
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
            "label_changes_when_fired": sum(1 for r in fired if r["label_changed"]),
            "confidence_only_when_fired": sum(
                1 for r in fired if (not r["label_changed"]) and r["confidence_changed"]
            ),
            "confidence_inflated": sum(1 for r in subset if r["confidence_inflated"]),
            "other_rule_intercepted": sum(
                1 for r in subset if r["rule_id"] and r["rule_id"] != focus
            ),
            "network_hit_reference": sum(1 for r in subset if r["network_in_reference"]),
            "final_hit_reference": sum(1 for r in subset if r["final_in_reference"]),
            "categories": dict(Counter(r["category"] for r in subset)),
        }

    report = {
        "audit_set": str(AUDIT_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "model_source": pred.model_source,
        "r4_revision": pred.r4_revision,
        "n_cases": len(rows),
        "metrics_by_focus_rule": metrics,
        "rows": rows,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_json = Path(args.out)
        if not out_json.is_absolute():
            out_json = ROOT / out_json
    elif r4_revision == "revised":
        # Never overwrite the frozen original baseline report with revised results.
        out_json = OUT_DIR / "heuristic_audit_v1_results_r4_revised.json"
    else:
        out_json = OUT_JSON
    out_md = out_json.with_suffix(".md") if out_json.suffix == ".json" else Path(str(out_json) + ".md")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Heuristic audit v1 summary (R1/R3/R4/R7)",
        "",
        f"- Cases: {len(rows)}",
        f"- Model: {pred.model_source} / {paths.selected}",
        f"- R4 revision: `{pred.r4_revision}`",
        f"- Audit set: `{AUDIT_PATH.name}` (independent of holdout 72)",
        "",
        "## Metrics by focus rule",
        "",
    ]
    for focus, m in metrics.items():
        lines.append(f"### {focus}")
        for k, v in m.items():
            if k == "categories":
                continue
            lines.append(f"- {k}: {v}")
        lines.append("")
        fps = [r for r in by_focus[focus] if r["false_positive_focus"]]
        fns = [r for r in by_focus[focus] if r["false_negative_focus"]]
        if fps:
            lines.append("False positives:")
            for r in fps:
                lines.append(
                    f"- {r['id']}: rule={r['rule_id']} triggers={[t.get('trigger') for t in r['triggers_matched']]} :: {r['text']}"
                )
            lines.append("")
        if fns:
            lines.append("False negatives (focus rule did not fire when expected):")
            for r in fns:
                lines.append(
                    f"- {r['id']}: actual_rule={r['rule_id']} raw={r['raw_emotion']} final={r['final_emotion']} :: {r['text']}"
                )
            lines.append("")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(out_json),
                "r4_revision": pred.r4_revision,
                "metrics": metrics,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
