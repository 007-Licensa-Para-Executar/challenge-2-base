#!/usr/bin/env python3
"""A/B compare R5 original vs revised on the frozen 24-case audit battery.

Does not write to SQLite. Does not overwrite prior audit reports.
Config held constant: baseline_tfidf + revised_r134; only EMOTION_R5_REVISION differs.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from models.emotion_predictor import (  # noqa: E402
    RULE_ASSESSMENT_ANXIETY,
    EmotionDiaryPredictor,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def metrics(rows: list[dict]) -> dict:
    tp = fp = fn = tn = 0
    for row in rows:
        expected = bool(row["r5_should_fire"])
        fired = bool(row["r5_fired"])
        if expected and fired:
            tp += 1
        elif not expected and fired:
            fp += 1
        elif expected and not fired:
            fn += 1
        else:
            tn += 1
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "final_ok": sum(1 for r in rows if r["final_acceptable"]),
        "n": len(rows),
    }


def run_battery(pred: EmotionDiaryPredictor, cases: list[dict]) -> list[dict]:
    out = []
    for case in cases:
        result = pred.predict(case["text"])
        fired = result.rule_id == RULE_ASSESSMENT_ANXIETY
        final = result.primary_emotion
        acceptable = case.get("acceptable_emotions") or []
        # nojinho maps to nojo taxonomy id in some outputs
        ok = final in acceptable or (final == "nojo" and "nojinho" in acceptable)
        out.append(
            {
                "id": case["id"],
                "category": case.get("category"),
                "r5_should_fire": case["r5_should_fire"],
                "r5_fired": fired,
                "rule_id": result.rule_id,
                "rule_variant": (result.emotion_provenance or {})
                .get("heuristics", {})
                .get("rule_variant"),
                "raw_emotion": result.raw_primary_emotion,
                "final_emotion": final,
                "confidence": round(float(result.confidence), 4),
                "final_acceptable": ok,
                "triggers": [
                    t.get("trigger") for t in (result.triggers_matched or []) if isinstance(t, dict)
                ],
            }
        )
    return out


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    cases_path = ROOT / "evaluation/emotion-v2-r5-audit/r5_dev_cases_v1.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]

    model_path = ROOT / "dist/emotion-v2/baseline_tfidf/emotion_classifier.joblib"

    freeze = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "predictor_sha256_at_freeze_start": None,  # filled by FREEZE.json separately
        "emotion_classifier_sha256": sha256_file(model_path),
        "theme_v2_balanced_mlp_sha256": sha256_file(
            ROOT / "dist/theme-v2/balanced/best_theme_mlp.pt"
        ),
        "theme_embedder_sha256": sha256_file(ROOT / "dist/theme-v2/balanced/theme_embedder.joblib"),
        "audit_battery": str(cases_path.relative_to(ROOT)),
        "audit_package_sha256_preserved": (
            ROOT / "evaluation/emotion-v2-r5-audit/FROZEN"
        ).read_text(encoding="utf-8").strip(),
        "rule_order": ["R1", "R2", "R3", "R4", "R5", "R6", "R7"],
        "compare_config": {
            "emotion_profile": "baseline_tfidf",
            "heuristic_profile": "revised_r134",
            "r2_r6_r7": "original",
            "only_diff": "EMOTION_R5_REVISION original vs revised",
        },
    }

    common = dict(
        model_path=model_path,
        allow_contingency_fallback=False,
        model_profile="baseline-tfidf",
        validate_pipeline=True,
        heuristic_profile="revised_r134",
    )
    pred_a = EmotionDiaryPredictor(**common, r5_revision="original")
    pred_b = EmotionDiaryPredictor(**common, r5_revision="revised")

    rows_a = run_battery(pred_a, cases)
    rows_b = run_battery(pred_b, cases)
    met_a = metrics(rows_a)
    met_b = metrics(rows_b)

    fp_fixed = [
        a["id"]
        for a, b in zip(rows_a, rows_b, strict=True)
        if a["r5_fired"] and not a["r5_should_fire"] and not b["r5_fired"]
    ]
    fn_new = [
        a["id"]
        for a, b in zip(rows_a, rows_b, strict=True)
        if a["r5_should_fire"] and a["r5_fired"] and not b["r5_fired"]
    ]
    fear_kept = [
        b["id"]
        for a, b in zip(rows_a, rows_b, strict=True)
        if a["r5_should_fire"] and b["r5_fired"]
    ]
    intercepted = [
        b["id"]
        for b in rows_b
        if b["rule_id"] and b["rule_id"] != RULE_ASSESSMENT_ANXIETY
    ]

    payload = {
        "freeze": freeze,
        "original": {"metrics": met_a, "rows": rows_a},
        "revised": {"metrics": met_b, "rows": rows_b},
        "delta": {
            "fp_before": met_a["fp"],
            "fp_after": met_b["fp"],
            "fn_before": met_a["fn"],
            "fn_after": met_b["fn"],
            "precision_before": met_a["precision"],
            "precision_after": met_b["precision"],
            "recall_before": met_a["recall"],
            "recall_after": met_b["recall"],
            "fp_fixed_ids": fp_fixed,
            "fn_new_ids": fn_new,
            "fear_cases_kept_ids": fear_kept,
            "prior_rule_intercepts_revised": intercepted,
        },
    }
    out_path = out_dir / "r5_dev_compare_metrics.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"wrote": str(out_path), "delta": payload["delta"], "metrics": {"A": met_a, "B": met_b}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
