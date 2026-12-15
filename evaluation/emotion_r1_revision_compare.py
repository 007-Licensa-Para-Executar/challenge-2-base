#!/usr/bin/env python3
"""Compare original vs revised R1 on the frozen 49-case heuristic audit.

Locks R3/R4 to original so the delta isolates R1. Does not rewrite baseline reports.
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
OUT_JSON = OUT_DIR / "heuristic_audit_v1_r1_revision_compare.json"
OUT_MD = OUT_DIR / "heuristic_audit_v1_r1_revision_compare.md"


def _run(cases: list[dict], *, r1_revision: str, paths) -> tuple[list[dict], dict]:
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r1_revision=r1_revision,
        r3_revision="original",
        r4_revision="original",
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
                "judgment": judgment,
                "false_positive_focus": fp,
                "false_negative_focus": fn,
                "final_in_reference": prov.get("final", {}).get("emotion")
                in set(case["reference_emotions"]),
                "normalized_preview": strip_accents_text(case["text"])[:80],
                "r1_revision": pred.r1_revision,
                "r3_revision": pred.r3_revision,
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
            "false_positives": sum(1 for r in subset if r["false_positive_focus"]),
            "false_negatives": sum(1 for r in subset if r["false_negative_focus"]),
            "final_hit_reference": sum(1 for r in subset if r["final_in_reference"]),
            "other_rule_when_focus": sum(
                1 for r in subset if r["rule_id"] and r["rule_id"] != focus
            ),
            "categories": dict(Counter(r["category"] for r in subset)),
        }
    return rows, metrics


def main() -> None:
    payload = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})

    original_rows, original_metrics = _run(cases, r1_revision="original", paths=paths)
    revised_rows, revised_metrics = _run(cases, r1_revision="revised", paths=paths)

    by_o = {r["id"]: r for r in original_rows}
    by_r = {r["id"]: r for r in revised_rows}
    r1_ids = [c["id"] for c in cases if c["focus_rule"] == "R1_hostility"]
    deltas = []
    later_rule_releases = []
    for cid in r1_ids:
        a, b = by_o[cid], by_r[cid]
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
                        "final": a["final_emotion"],
                        "triggers": [t.get("trigger") for t in a["triggers_matched"]],
                        "fp": a["false_positive_focus"],
                        "fn": a["false_negative_focus"],
                        "final_in_reference": a["final_in_reference"],
                    },
                    "revised": {
                        "rule_id": b["rule_id"],
                        "final": b["final_emotion"],
                        "triggers": [t.get("trigger") for t in b["triggers_matched"]],
                        "fp": b["false_positive_focus"],
                        "fn": b["false_negative_focus"],
                        "final_in_reference": b["final_in_reference"],
                        "rule_variant": b["rule_variant"],
                    },
                }
            )
        if (
            a["rule_id"] == "R1_hostility"
            and b["rule_id"] not in {None, "R1_hostility"}
        ):
            later_rule_releases.append(
                {
                    "id": cid,
                    "from_r1_to": b["rule_id"],
                    "text": a["text"],
                    "note": "R1 abstained; later heuristic fired (chain release, not network alone).",
                }
            )

    non_r1_drift = []
    for cid, a in by_o.items():
        if a["focus_rule"] == "R1_hostility":
            continue
        b = by_r[cid]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or abs(float(a["final_confidence"] or 0) - float(b["final_confidence"] or 0)) > 1e-9
        ):
            non_r1_drift.append(cid)

    report = {
        "audit_set": str(AUDIT_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "r3_locked": "original",
        "r4_locked": "original",
        "original": {"metrics_by_focus_rule": original_metrics, "rows": original_rows},
        "revised": {"metrics_by_focus_rule": revised_metrics, "rows": revised_rows},
        "r1_deltas": deltas,
        "later_rule_releases": later_rule_releases,
        "non_r1_focus_drift_ids": non_r1_drift,
        "acceptance": {
            "r1_fp_original": original_metrics["R1_hostility"]["false_positives"],
            "r1_fp_revised": revised_metrics["R1_hostility"]["false_positives"],
            "r1_fn_original": original_metrics["R1_hostility"]["false_negatives"],
            "r1_fn_revised": revised_metrics["R1_hostility"]["false_negatives"],
            "r1_final_hit_original": original_metrics["R1_hostility"]["final_hit_reference"],
            "r1_final_hit_revised": revised_metrics["R1_hostility"]["final_hit_reference"],
            "fp_reduced": revised_metrics["R1_hostility"]["false_positives"]
            < original_metrics["R1_hostility"]["false_positives"],
            "fn_not_increased": revised_metrics["R1_hostility"]["false_negatives"]
            <= original_metrics["R1_hostility"]["false_negatives"],
            "non_r1_unchanged": len(non_r1_drift) == 0,
        },
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# R1 revision compare (frozen audit v1; R3/R4 locked original)",
        "",
        (f"- FP {original_metrics['R1_hostility']['false_positives']} → "
        f"{revised_metrics['R1_hostility']['false_positives']}"),
        (f"- FN {original_metrics['R1_hostility']['false_negatives']} → "
        f"{revised_metrics['R1_hostility']['false_negatives']}"),
        (f"- Final-in-ref {original_metrics['R1_hostility']['final_hit_reference']} → "
        f"{revised_metrics['R1_hostility']['final_hit_reference']}"),
        f"- Later-rule releases after R1 abstain: {len(later_rule_releases)}",
        f"- Non-R1 drift: {len(non_r1_drift)}",
        "",
        "## Deltas",
        "",
    ]
    for d in deltas:
        lines.append(
            f"- {d['id']} ({d['category']}): "
            f"{d['original']['rule_id']}/{d['original']['final']} → "
            f"{d['revised']['rule_id']}/{d['revised']['final']} "
            f"fp {d['original']['fp']}→{d['revised']['fp']} "
            f"fn {d['original']['fn']}→{d['revised']['fn']}"
        )
    if later_rule_releases:
        lines.append("")
        lines.append("## Chain releases (R1 off → later rule)")
        for item in later_rule_releases:
            lines.append(f"- {item['id']}: → {item['from_r1_to']}")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(OUT_JSON),
                "acceptance": report["acceptance"],
                "deltas": [d["id"] for d in deltas],
                "later_rule_releases": later_rule_releases,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
