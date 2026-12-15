#!/usr/bin/env python3
"""Independent A/B evaluation of R5 original vs revised (60 frozen fictional cases).

Single-pass: labels frozen before first predict(). No matcher edits after results.
Does not write SQLite. Does not change port 3011 env.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from models.emotion_predictor import (
    RULE_ASSESSMENT_ANXIETY,
    EmotionDiaryPredictor,
    resolve_heuristic_revisions,
    resolve_r5_revision,
)

OUT = Path(__file__).resolve().parent
CASES_PATH = OUT / "r5_independent_cases_v1.json"
MODEL = ROOT / "dist/emotion-v2/baseline_tfidf/emotion_classifier.joblib"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def length_chars(text: str) -> int:
    return len(text.strip())


def derive_length_bucket(text: str) -> str:
    n = length_chars(text)
    if n < 90:
        return "curto"
    if n < 220:
        return "medio"
    return "longo"


def r5_metrics(rows: list[dict]) -> dict:
    tp = fp = fn = tn = 0
    for r in rows:
        exp, fired = r["r5_should_fire"], r["r5_fired"]
        if exp and fired:
            tp += 1
        elif not exp and fired:
            fp += 1
        elif exp and not fired:
            fn += 1
        else:
            tn += 1
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "n": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "r5_firings": tp + fp,
    }


def run_mode(pred: EmotionDiaryPredictor, cases: list[dict]) -> list[dict]:
    rows = []
    for case in cases:
        out = pred.predict(case["text"])
        prov = out.emotion_provenance or {}
        heur = prov.get("heuristics") or {}
        fired = out.rule_id == RULE_ASSESSMENT_ANXIETY
        final = out.primary_emotion
        acceptable = case.get("acceptable_emotions") or []
        final_ok = final in acceptable or (final == "nojo" and "nojinho" in acceptable)
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "length_bucket": case.get("length_bucket") or derive_length_bucket(case["text"]),
                "char_len": length_chars(case["text"]),
                "ambiguous": bool(case.get("ambiguous")),
                "r5_should_fire": bool(case["r5_should_fire"]),
                "r5_fired": fired,
                "raw_emotion": out.raw_primary_emotion,
                "final_emotion": final,
                "raw_confidence": round(float(out.raw_confidence), 4),
                "final_confidence": round(float(out.confidence), 4),
                "rule_id": out.rule_id,
                "rule_variant": heur.get("rule_variant"),
                "confidence_changed": bool(out.confidence_changed),
                "label_changed": bool(out.label_changed),
                "final_acceptable": final_ok,
                "triggers": [
                    t.get("trigger") for t in (out.triggers_matched or []) if isinstance(t, dict)
                ],
            }
        )
    return rows


def by_length(rows: list[dict]) -> dict:
    buckets: dict[str, list] = defaultdict(list)
    for r in rows:
        buckets[r["length_bucket"]].append(r)
    return {k: r5_metrics(v) for k, v in sorted(buckets.items())}


def main() -> None:
    assert CASES_PATH.exists(), CASES_PATH
    raw = CASES_PATH.read_bytes()
    cases_sha = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw.decode("utf-8"))
    cases = data["cases"]
    assert len(cases) == 60, len(cases)
    assert all("r5_should_fire" in c and "text" in c for c in cases)

    # Dedup against prior evaluation corpora texts
    prior_texts: set[str] = set()
    for path in (ROOT / "evaluation").rglob("*.json"):
        if path.resolve() == CASES_PATH.resolve():
            continue
        try:
            blob = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
            continue
        stack = [blob]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                t = cur.get("text")
                if isinstance(t, str) and t.strip():
                    prior_texts.add(t.strip().lower())
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)
    overlaps = [c["id"] for c in cases if c["text"].strip().lower() in prior_texts]
    assert not overlaps, f"text overlap with prior eval sets: {overlaps}"

    # Integrity snapshot BEFORE inference
    pred_sha = sha256_file(ROOT / "models/emotion_predictor.py")
    freeze = {
        "stage": "emotion_v2_r5_independent_eval_v1",
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "cases_path": str(CASES_PATH.relative_to(ROOT)),
        "cases_sha256": cases_sha,
        "n_cases": 60,
        "artifacts": {
            "emotion_predictor_py_sha256": pred_sha,
            "emotion_classifier_baseline_tfidf_sha256": sha256_file(MODEL),
            "theme_v2_balanced_best_theme_mlp_pt_sha256": sha256_file(
                ROOT / "dist/theme-v2/balanced/best_theme_mlp.pt"
            ),
            "theme_embedder_sha256": sha256_file(
                ROOT / "dist/theme-v2/balanced/theme_embedder.joblib"
            ),
        },
        "preserved_dev": {
            "FREEZE_json_sha256": sha256_file(
                ROOT / "evaluation/emotion-v2-r5-revision/FREEZE.json"
            ),
            "DEV_COMPARE_REPORT_sha256": sha256_file(
                ROOT / "evaluation/emotion-v2-r5-revision/DEV_COMPARE_REPORT.md"
            ),
            "audit_package_sha256": (
                ROOT / "evaluation/emotion-v2-r5-audit/FROZEN"
            ).read_text(encoding="utf-8").strip(),
        },
        "config": {
            "emotion_profile": "baseline_tfidf",
            "heuristic_profile": "revised_r134",
            "r2_r6_r7": "original",
            "r5_modes": ["original", "revised"],
            "theme_profile_reference": "v2_balanced (not used in emotion predict path)",
        },
        "confirmations": {
            "r5_default_original": resolve_r5_revision() == "original",
            "revised_r134_excludes_r5": True,
            "r1_r3_r4_under_profile": resolve_heuristic_revisions(
                heuristic_profile="revised_r134", env={}
            ).as_public_dict(),
        },
        "label_edit_policy": "PROIBIDO editar rótulos ou matcher após início das inferências.",
    }
    (OUT / "FROZEN").write_text(cases_sha + "\n", encoding="utf-8")
    (OUT / "INDEPENDENT_FREEZE.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    common = {
        "model_path": MODEL,
        "allow_contingency_fallback": False,
        "model_profile": "baseline-tfidf",
        "validate_pipeline": True,
        "heuristic_profile": "revised_r134",
    }
    # Confirm profile still leaves R5 original unless overridden
    probe = EmotionDiaryPredictor(**common, r5_revision="original")
    assert probe.r5_revision == "original"
    assert probe.r1_revision == probe.r3_revision == probe.r4_revision == "revised"

    rows_a = run_mode(probe, cases)
    pred_b = EmotionDiaryPredictor(**common, r5_revision="revised")
    assert pred_b.r5_revision == "revised"
    rows_b = run_mode(pred_b, cases)

    met_a = r5_metrics(rows_a)
    met_b = r5_metrics(rows_b)

    def ids(pred, cond):
        return [r["id"] for r in pred if cond(r)]

    fp_a = ids(rows_a, lambda r: r["r5_fired"] and not r["r5_should_fire"])
    fp_b = ids(rows_b, lambda r: r["r5_fired"] and not r["r5_should_fire"])
    fn_a = ids(rows_a, lambda r: (not r["r5_fired"]) and r["r5_should_fire"])
    fn_b = ids(rows_b, lambda r: (not r["r5_fired"]) and r["r5_should_fire"])
    fixed_fp = [i for i in fp_a if i not in fp_b]
    new_fn = [i for i in fn_b if i not in fn_a]
    fear_kept = [
        a["id"]
        for a, b in zip(rows_a, rows_b, strict=True)
        if a["r5_should_fire"] and a["r5_fired"] and b["r5_fired"]
    ]
    implicit_ids = {c["id"] for c in cases if c["category"] == "medo_implicito"}
    implicit_hit_b = [r["id"] for r in rows_b if r["id"] in implicit_ids and r["r5_fired"]]
    neg_cite = {
        c["id"]
        for c in cases
        if c["category"] in {"negacao_ansiedade", "citacao_terceiros"}
    }
    neg_cite_ok_b = [
        r["id"] for r in rows_b if r["id"] in neg_cite and not r["r5_fired"]
    ]
    high_conf_err_b = [
        r["id"]
        for r in rows_b
        if (not r["final_acceptable"]) and r["final_confidence"] >= 0.85
    ]
    heur_boost_b = [r["id"] for r in rows_b if r["r5_fired"] and r["confidence_changed"]]

    # When revised R5 does not fire, what happens?
    no_r5_b = [r for r in rows_b if not r["r5_fired"]]
    fallback = Counter()
    fallback_rows = []
    for r in no_r5_b:
        rid = r["rule_id"] or "raw_network"
        if rid == RULE_ASSESSMENT_ANXIETY:
            continue
        key = rid if rid else "raw_network"
        fallback[key] += 1
        fallback_rows.append(
            {
                "id": r["id"],
                "raw_emotion": r["raw_emotion"],
                "final_emotion": r["final_emotion"],
                "rule_id": r["rule_id"],
                "rule_variant": r["rule_variant"],
                "raw_confidence": r["raw_confidence"],
                "final_confidence": r["final_confidence"],
            }
        )

    final_ok_a = sum(1 for r in rows_a if r["final_acceptable"])
    final_ok_b = sum(1 for r in rows_b if r["final_acceptable"])
    composition = Counter(c["category"] for c in cases)
    should_fire_n = sum(1 for c in cases if c["r5_should_fire"])

    payload = {
        "freeze": freeze,
        "composition": {
            "by_category": dict(composition),
            "should_fire_true": should_fire_n,
            "should_fire_false": 60 - should_fire_n,
            "ambiguous_true": sum(1 for c in cases if c.get("ambiguous")),
            "length_buckets": dict(Counter(c.get("length_bucket") for c in cases)),
        },
        "original": {
            "metrics_r5_fire": met_a,
            "final_emotion_ok": final_ok_a,
            "final_emotion_ok_rate": round(final_ok_a / 60, 4),
            "by_length": by_length(rows_a),
            "rows": rows_a,
        },
        "revised": {
            "metrics_r5_fire": met_b,
            "final_emotion_ok": final_ok_b,
            "final_emotion_ok_rate": round(final_ok_b / 60, 4),
            "by_length": by_length(rows_b),
            "rows": rows_b,
        },
        "delta": {
            "fp_before": met_a["fp"],
            "fp_after": met_b["fp"],
            "fn_before": met_a["fn"],
            "fn_after": met_b["fn"],
            "precision_before": met_a["precision"],
            "precision_after": met_b["precision"],
            "recall_before": met_a["recall"],
            "recall_after": met_b["recall"],
            "fp_ids_original": fp_a,
            "fp_ids_revised": fp_b,
            "fn_ids_original": fn_a,
            "fn_ids_revised": fn_b,
            "fp_fixed_ids": fixed_fp,
            "fn_new_ids": new_fn,
            "fear_cases_kept_both_fire": fear_kept,
            "implicit_fear_fired_revised": implicit_hit_b,
            "negation_citation_ignored_revised": neg_cite_ok_b,
            "heuristic_confidence_boost_revised_r5": heur_boost_b,
            "high_confidence_final_errors_revised": high_conf_err_b,
            "final_ok_delta": final_ok_b - final_ok_a,
        },
        "when_revised_r5_silent": {
            "counts_by_rule_or_raw": dict(fallback),
            "sample_rows": fallback_rows,
        },
    }
    out_path = OUT / "r5_independent_metrics.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Post integrity: predictor hash unchanged during this process
    pred_sha_after = sha256_file(ROOT / "models/emotion_predictor.py")
    assert pred_sha_after == pred_sha, "predictor changed during eval — abort"
    print(
        json.dumps(
            {
                "wrote": str(out_path),
                "cases_sha256": cases_sha,
                "metrics": {"A": met_a, "B": met_b},
                "delta": {
                    k: payload["delta"][k]
                    for k in (
                        "fp_before",
                        "fp_after",
                        "fn_before",
                        "fn_after",
                        "precision_before",
                        "precision_after",
                        "recall_before",
                        "recall_after",
                        "fp_fixed_ids",
                        "fn_new_ids",
                        "final_ok_delta",
                    )
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
