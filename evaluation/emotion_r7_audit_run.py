#!/usr/bin/env python3
"""R7 deep audit (diagnostic only — does not modify R7).

Compares R7 under:
  A) R1/R3/R4 original
  B) R1/R3/R4 revised

Also runs a light diagnostic on the frozen audit_v1 R7-focused cases.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from agents.extractor.sentiment import analyze_polarity
from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor

ROOT = Path(__file__).resolve().parents[1]
DEV_PATH = Path(__file__).with_name("emotion_r7_audit_dev_v1.json")
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "r7_audit_v1_report.json"
OUT_MD = OUT_DIR / "r7_audit_v1_report.md"
INTEGRITY = OUT_DIR / "r7_audit_v1_integrity.json"

R7 = "R7_negative_polarity_veto"
EARLIER = {
    "R1_hostility",
    "R2_positive_polarity_veto",
    "R3_grief",
    "R4_disgust",
    "R5_assessment_anxiety",
    "R6_dejection",
}
NEG = ("tristeza", "medo", "raiva", "nojo")
RAW_ELIGIBLE = ("alegria", "surpresa", "neutro")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _judge_intervention(case: dict, row: dict) -> str | None:
    """Classify R7 intervention quality when it fired (scored cases only)."""
    if row["rule_id"] != R7:
        return None
    if case.get("indeterminate") or case.get("expected_r7_should_fire") is None:
        return "indeterminate_fire"
    refs = set(case.get("reference_emotions") or [])
    raw_ok = row["raw_emotion"] in refs
    final_ok = row["final_emotion"] in refs
    should = bool(case.get("expected_r7_should_fire"))
    if should and final_ok and not raw_ok:
        return "correction"
    if should and final_ok:
        return "helpful_or_neutral"
    if (not should) and (not final_ok):
        return "introduced_error"
    if (not should) and final_ok:
        return "unnecessary_but_final_ok"
    if should and not final_ok:
        return "fired_but_wrong_emotion"
    return "other"


def _run(cases: list[dict], *, r134: str, paths) -> list[dict]:
    rev = "revised" if r134 == "revised" else "original"
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r1_revision=rev,
        r3_revision=rev,
        r4_revision=rev,
    )
    rows = []
    for case in cases:
        text = case["text"]
        pol = analyze_polarity(text).score
        out = pred.predict(text)
        prov = out.emotion_provenance or {}
        heur = prov.get("heuristics") or {}
        raw = prov.get("raw", {}).get("emotion")
        final = prov.get("final", {}).get("emotion")
        raw_conf = float(prov.get("raw", {}).get("confidence") or 0)
        final_conf = float(prov.get("final", {}).get("confidence") or 0)
        rule_id = heur.get("rule_id")
        probs = out.probabilities or {}
        thresholds = out.thresholds or {}
        neg_rel = {
            c: float(probs.get(c, 0.0)) / max(float(thresholds.get(c, 0.5)), 1e-6) for c in NEG
        }
        best_neg = max(neg_rel, key=neg_rel.get)
        best_neg_prob = float(probs.get(best_neg, 0.0))
        polarity_eligible = (pol <= -0.15) and (raw in RAW_ELIGIBLE)
        intercepted = polarity_eligible and rule_id in EARLIER
        fired = rule_id == R7
        # opportunity: polarity gate on raw (independent of earlier rules)
        opportunity = polarity_eligible
        refs = set(case.get("reference_emotions") or [])
        low_support = fired and best_neg_prob < 0.35
        # confidence after R7 is model prob of chosen class — not a calibrated post-hoc score
        confidence_is_model_prob = fired
        inadequate_high_conf = (
            fired
            and (not (final in refs))
            and final_conf >= 0.5
            and case.get("expected_r7_should_fire") is False
        )
        row = {
            "id": case["id"],
            "category": case["category"],
            "length": case.get("length"),
            "text": text,
            "reference_emotions": case.get("reference_emotions"),
            "primary_acceptable": case.get("primary_acceptable"),
            "reference_rationale": case.get("reference_rationale"),
            "expected_r7_should_fire": case.get("expected_r7_should_fire"),
            "indeterminate": bool(case.get("indeterminate")),
            "polarity_score": round(float(pol), 6),
            "raw_emotion": raw,
            "raw_confidence": raw_conf,
            "final_emotion": final,
            "final_confidence": final_conf,
            "rule_id": rule_id,
            "rule_variant": heur.get("rule_variant"),
            "triggers_matched": heur.get("triggers_matched") or [],
            "polarity_score_used": heur.get("polarity_score_used"),
            "label_changed": heur.get("label_changed"),
            "confidence_changed": heur.get("confidence_changed"),
            "schema_version": prov.get("schema_version"),
            "model_source": prov.get("model_source"),
            "opportunity": opportunity,
            "intercepted_by_earlier": intercepted,
            "r7_fired": fired,
            "best_neg_candidate": best_neg,
            "best_neg_prob": round(best_neg_prob, 6),
            "best_neg_relative": round(float(neg_rel[best_neg]), 6),
            "neg_relative_scores": {k: round(v, 6) for k, v in neg_rel.items()},
            "low_neural_support": low_support,
            "confidence_is_chosen_class_prob": confidence_is_model_prob,
            "raw_in_reference": raw in refs,
            "final_in_reference": final in refs,
            "raw_was_correct": raw in refs,
            "r7_overwrote_correct_raw": fired and (raw in refs) and (final not in refs),
            "pol_neg_emotion_unclear": (
                pol <= -0.15
                and case.get("category") in {"pol_neg_sem_emocao", "neutro_lexico_neg", "reclamacao_cotidiana"}
            ),
            "inadequate_elevated_confidence": inadequate_high_conf,
            "context_r134": r134,
            "r1": pred.r1_revision,
            "r3": pred.r3_revision,
            "r4": pred.r4_revision,
        }
        row["intervention_tag"] = _judge_intervention(case, row)
        rows.append(row)
    return rows


def _metrics(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r["indeterminate"]]
    fired = [r for r in rows if r["r7_fired"]]
    opportunities = [r for r in rows if r["opportunity"]]
    intercepted = [r for r in rows if r["intercepted_by_earlier"]]
    # precision among scored expected labels
    tp = sum(
        1
        for r in scored
        if r["r7_fired"] and r["expected_r7_should_fire"] is True
    )
    fp = sum(
        1
        for r in scored
        if r["r7_fired"] and r["expected_r7_should_fire"] is False
    )
    fn = sum(
        1
        for r in scored
        if (not r["r7_fired"]) and r["expected_r7_should_fire"] is True and r["opportunity"]
        and not r["intercepted_by_earlier"]
    )
    # also FN if expected fire but intercepted? That's not R7's fault — count separately
    blocked_expected = sum(
        1
        for r in scored
        if r["expected_r7_should_fire"] is True and r["intercepted_by_earlier"]
    )
    tags = Counter(r["intervention_tag"] for r in fired if r["intervention_tag"])
    chosen = Counter(r["final_emotion"] for r in fired)
    improve = tags.get("correction", 0) + tags.get("helpful_or_neutral", 0)
    worsen = tags.get("introduced_error", 0) + tags.get("fired_but_wrong_emotion", 0)
    return {
        "n": len(rows),
        "n_scored": len(scored),
        "opportunities": len(opportunities),
        "intercepted": len(intercepted),
        "intercepted_by_rule": dict(
            Counter(r["rule_id"] for r in intercepted)
        ),
        "firings": len(fired),
        "tp": tp,
        "fp": fp,
        "fn_reachable": fn,
        "expected_but_blocked_earlier": blocked_expected,
        "precision": round(tp / (tp + fp), 4) if (tp + fp) else None,
        "intervention_tags": dict(tags),
        "improve_like": improve,
        "worsen_like": worsen,
        "improve_rate_among_fires": round(improve / len(fired), 4) if fired else None,
        "worsen_rate_among_fires": round(worsen / len(fired), 4) if fired else None,
        "emotions_chosen": dict(chosen),
        "low_neural_support_fires": sum(1 for r in fired if r["low_neural_support"]),
        "overwrote_correct_raw": sum(1 for r in fired if r["r7_overwrote_correct_raw"]),
        "inadequate_elevated_confidence": sum(
            1 for r in fired if r["inadequate_elevated_confidence"]
        ),
        "mean_raw_conf_when_fired": round(
            sum(r["raw_confidence"] for r in fired) / len(fired), 4
        )
        if fired
        else None,
        "mean_final_conf_when_fired": round(
            sum(r["final_confidence"] for r in fired) / len(fired), 4
        )
        if fired
        else None,
        "mean_best_neg_prob_when_fired": round(
            sum(r["best_neg_prob"] for r in fired) / len(fired), 4
        )
        if fired
        else None,
        "final_in_reference": sum(1 for r in rows if r["final_in_reference"]),
        "pol_neg_unclear_and_fired": sum(
            1 for r in fired if r["pol_neg_emotion_unclear"]
        ),
        "provenance_r7_ok": all(
            (not r["r7_fired"])
            or (
                r["schema_version"] == 1
                and r["rule_id"] == R7
                and r["triggers_matched"] == []
                and r["polarity_score_used"] is not None
                and r.get("rule_variant") in (None,)
            )
            for r in rows
        ),
        "by_category": {
            cat: {
                "n": sum(1 for r in rows if r["category"] == cat),
                "opportunities": sum(1 for r in rows if r["category"] == cat and r["opportunity"]),
                "firings": sum(1 for r in rows if r["category"] == cat and r["r7_fired"]),
                "intercepted": sum(
                    1 for r in rows if r["category"] == cat and r["intercepted_by_earlier"]
                ),
            }
            for cat in sorted({r["category"] for r in rows})
        },
    }


def _audit_r7_slice(paths) -> dict:
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    cases = [c for c in audit["cases"] if c.get("focus_rule") == R7]
    out = {}
    for label in ("original", "revised"):
        rows = _run(cases, r134=label, paths=paths)
        out[label] = {
            "n": len(rows),
            "metrics": _metrics(rows),
            "firings": [
                {
                    "id": r["id"],
                    "rule": r["rule_id"],
                    "raw": r["raw_emotion"],
                    "final": r["final_emotion"],
                    "pol": r["polarity_score"],
                    "best_neg_prob": r["best_neg_prob"],
                }
                for r in rows
                if r["r7_fired"] or r["opportunity"]
            ],
        }
    return out


def main() -> None:
    payload = json.loads(DEV_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert payload.get("label_frozen_before_inference") is True
    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})

    src = (ROOT / "models" / "emotion_predictor.py").read_text(encoding="utf-8")
    start = src.index("# 7. Veto Clínico por Polaridade Negativa")
    end = src.index("profile = get_divertidamente_emotion")
    integrity = {
        "emotion_predictor_py": _sha256_file(ROOT / "models" / "emotion_predictor.py"),
        "r7_block_sha256": hashlib.sha256(src[start:end].encode()).hexdigest(),
        "emotion_tfidf": _sha256_file(paths.model_path),
        "eval_set": _sha256_file(DEV_PATH),
        "prior_r134_interaction": _sha256_file(OUT_DIR / "r134_interaction_eval_v1_compare.json"),
        "prior_r1_independent": _sha256_file(OUT_DIR / "r1_independent_eval_v1_compare.json"),
        "audit_only": True,
        "no_r7_code_change": True,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    INTEGRITY.write_text(json.dumps(integrity, indent=2) + "\n", encoding="utf-8")

    rows_a = _run(cases, r134="original", paths=paths)
    rows_b = _run(cases, r134="revised", paths=paths)
    m_a = _metrics(rows_a)
    m_b = _metrics(rows_b)

    # deltas A vs B for same ids
    by_a = {r["id"]: r for r in rows_a}
    deltas = []
    for b in rows_b:
        a = by_a[b["id"]]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or a["r7_fired"] != b["r7_fired"]
            or a["intercepted_by_earlier"] != b["intercepted_by_earlier"]
        ):
            deltas.append(
                {
                    "id": b["id"],
                    "category": b["category"],
                    "text": b["text"],
                    "A_original_r134": {
                        "rule": a["rule_id"],
                        "raw": a["raw_emotion"],
                        "final": a["final_emotion"],
                        "pol": a["polarity_score"],
                        "r7": a["r7_fired"],
                        "intercepted": a["intercepted_by_earlier"],
                    },
                    "B_revised_r134": {
                        "rule": b["rule_id"],
                        "variant": b["rule_variant"],
                        "raw": b["raw_emotion"],
                        "final": b["final_emotion"],
                        "pol": b["polarity_score"],
                        "r7": b["r7_fired"],
                        "intercepted": b["intercepted_by_earlier"],
                    },
                }
            )

    fired_examples = {
        "A": [
            {
                "id": r["id"],
                "category": r["category"],
                "raw": r["raw_emotion"],
                "final": r["final_emotion"],
                "raw_conf": r["raw_confidence"],
                "final_conf": r["final_confidence"],
                "pol": r["polarity_score"],
                "best_neg_prob": r["best_neg_prob"],
                "tag": r["intervention_tag"],
                "refs": r["reference_emotions"],
                "text": r["text"],
            }
            for r in rows_a
            if r["r7_fired"]
        ],
        "B": [
            {
                "id": r["id"],
                "category": r["category"],
                "raw": r["raw_emotion"],
                "final": r["final_emotion"],
                "raw_conf": r["raw_confidence"],
                "final_conf": r["final_confidence"],
                "pol": r["polarity_score"],
                "best_neg_prob": r["best_neg_prob"],
                "tag": r["intervention_tag"],
                "refs": r["reference_emotions"],
                "text": r["text"],
            }
            for r in rows_b
            if r["r7_fired"]
        ],
    }

    implementation = {
        "condition": "pol_score <= -0.15 AND effective_primary in {alegria, surpresa, neutro}",
        "note_effective_equals_raw_if_reached": (
            "R7 is last elif; if reached, no earlier rule fired, so effective_primary == raw_primary."
        ),
        "candidate_selection": "argmax_c probs[c]/threshold[c] for c in {tristeza,medo,raiva,nojo}",
        "final_confidence": (
            "probs[best_neg] — this is the neural probability of the *chosen* class, "
            "not a calibrated confidence of the polarity decision, and not a floor like R1–R6."
        ),
        "relative_score": "P/threshold of best_neg (NOT a calibrated probability)",
        "triggers_matched": "always empty for R7; polarity_score_used is recorded",
        "risk_of_low_support": (
            "best_neg can win with low absolute probability if other negatives are lower"
        ),
        "safety": {
            "polarity_is_not_textual_risk": True,
            "emotion_is_not_theme": True,
            "missing_negative_emotion_is_not_safety_clearance": True,
        },
    }

    proposals = [
        {
            "id": "P1",
            "title": "Require negative emotion evidence beyond polarity",
            "idea": "Gate R7 on lexical/soft cues or min neural support for the candidate.",
        },
        {
            "id": "P2",
            "title": "Do not override Neutro without explicit support",
            "idea": "If raw=neutro and no negative evidence, abstain instead of forcing a label.",
        },
        {
            "id": "P3",
            "title": "Preserve Surpresa when valence negative but emotion unclear",
            "idea": "Exclude surpresa from override set, or require stronger candidate margin.",
        },
        {
            "id": "P4",
            "title": "Do not convert Alegria→Tristeza on polarity alone",
            "idea": "Require contradiction evidence or high best_neg support before overriding alegria.",
        },
        {
            "id": "P5",
            "title": "Minimum neural support for candidate",
            "idea": "e.g. require probs[best_neg] >= tau or relative margin over second-best.",
        },
        {
            "id": "P6",
            "title": "Explicit non-intervention / uncertainty",
            "idea": "Allow abstention keeping raw when evidence insufficient; do not invent triggers.",
        },
        {
            "id": "P7",
            "title": "Stop treating P/threshold as calibrated confidence",
            "idea": "Keep relative_score as ranking feature; report final confidence as model prob with clear semantics, or separate fields.",
        },
    ]

    acceptance_criteria = [
        "Reduce FP overrides of neutro/surpresa/alegria without clear negative emotion evidence.",
        "Preserve known helpful cases (professional worry with raw alegria/neutro and negative polarity).",
        "Do not invent lexical triggers for R7 provenance.",
        "Do not raise textual-risk flags from polarity alone.",
        "Do not increase harmful FN of R1/R3/R4 revised when those are enabled.",
        "Confidence semantics documented: model class probability ≠ decision confidence.",
        "Rollback via unchanged default (R7 unchanged until explicit revision flag exists).",
        "Independent holdout required before any promotion; this audit set is development-only.",
    ]

    audit_slice = _audit_r7_slice(paths)

    report = {
        "implementation": implementation,
        "integrity": integrity,
        "dev_set": str(DEV_PATH.relative_to(ROOT)),
        "context_A_r134_original": {"metrics": m_a, "rows": rows_a, "firings": fired_examples["A"]},
        "context_B_r134_revised": {"metrics": m_b, "rows": rows_b, "firings": fired_examples["B"]},
        "deltas_A_vs_B": deltas,
        "audit_v1_r7_focus_diagnostic": audit_slice,
        "revision_proposals": proposals,
        "acceptance_criteria_future_revision": acceptance_criteria,
        "recommendation": {
            "modify_r7_now": False,
            "summary": (
                "R7 sometimes corrects mislabeled alegria/neutro under negative polarity, "
                "but often forces a specific negative emotion without sufficient evidence. "
                "Keep R7 original; plan a gated revision after this audit."
            ),
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# R7 audit v1 (no code changes)",
        "",
        "## Implementation",
        f"- {implementation['condition']}",
        f"- Confidence: {implementation['final_confidence']}",
        "",
        "## Dev battery (A=R134 original, B=R134 revised)",
        f"- Opportunities A/B: {m_a['opportunities']} / {m_b['opportunities']}",
        f"- Intercepted A/B: {m_a['intercepted']} / {m_b['intercepted']}",
        f"- Firings A/B: {m_a['firings']} / {m_b['firings']}",
        f"- Precision A/B: {m_a['precision']} / {m_b['precision']}",
        f"- Improve-like A/B: {m_a['improve_like']} / {m_b['improve_like']}",
        f"- Worsen-like A/B: {m_a['worsen_like']} / {m_b['worsen_like']}",
        f"- Low neural support fires A/B: {m_a['low_neural_support_fires']} / {m_b['low_neural_support_fires']}",
        f"- Overwrote correct raw A/B: {m_a['overwrote_correct_raw']} / {m_b['overwrote_correct_raw']}",
        "",
        "## Deltas when R134 revised",
        f"- n_deltas: {len(deltas)}",
        "",
    ]
    for d in deltas:
        lines.append(
            f"- {d['id']}: {d['A_original_r134']['rule']}/{d['A_original_r134']['final']} → "
            f"{d['B_revised_r134']['rule']}/{d['B_revised_r134']['final']}"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "wrote": str(OUT_JSON),
                "metrics_A": m_a,
                "metrics_B": m_b,
                "n_deltas": len(deltas),
                "deltas": deltas,
                "firings_A": fired_examples["A"],
                "firings_B": fired_examples["B"],
                "recommendation": report["recommendation"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
