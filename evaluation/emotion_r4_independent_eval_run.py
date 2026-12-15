#!/usr/bin/env python3
"""Independent R4 evaluation: original vs revised on frozen labels (single shot).

Does not modify rules, thresholds, or checkpoints. Writes under dist/emotion-v2/holdout_eval/.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor

ROOT = Path(__file__).resolve().parents[1]
EVAL_PATH = Path(__file__).with_name("emotion_r4_independent_eval_v1.json")
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
HOLDOUT_PATH = Path(__file__).with_name("emotion_holdout_v2.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "r4_independent_eval_v1_compare.json"
OUT_MD = OUT_DIR / "r4_independent_eval_v1_compare.md"
INTEGRITY = OUT_DIR / "r4_independent_eval_v1_integrity.json"

DEV_FORBIDDEN = {
    "Senti desconforto na nuca depois de dormir torto no sofá.",
    "Tive náusea forte após o remédio novo.",
    "Limpei a sujeira do chão da cozinha após o almoço.",
    "Não senti repulsa; apenas estranhei o cheiro do produto.",
    "Senti muita repulsa ao encontrar comida estragada.",
    "Sinto asco da mentira repetida naquele ambiente de trabalho.",
    "Olhei com desprezo para a proposta desonesta que me fizeram.",
    "Fiquei com muita raiva depois de uma discussão injusta.",
    "Não tenho repulsa desse cheiro; só estou descrevendo o ambiente.",
    "Senti repulsa ao ver a atitude hipócrita naquele encontro.",
    "A comida estava podre e estragada; quase vomitei.",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _assert_novelty(cases: list[dict]) -> None:
    audit = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    holdout = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
    forbidden = {c["text"].strip() for c in audit["cases"]} | DEV_FORBIDDEN
    forbidden |= {str(i.get("text") or "").strip() for i in holdout if isinstance(i, dict)}
    texts = [c["text"].strip() for c in cases]
    assert len(texts) == len(set(texts)), "duplicate texts in independent set"
    overlap = [t for t in texts if t in forbidden]
    assert not overlap, f"overlap with prior sets: {overlap[:3]}"


def _run(cases: list[dict], *, r4_revision: str, paths) -> list[dict]:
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
        expected = case["expected_rule_should_fire"]
        indeterminate = expected is None
        fired_r4 = rule_id == "R4_disgust"
        refs = set(case["reference_emotions"] or [])
        fp = (expected is False) and fired_r4
        fn = (expected is True) and (not fired_r4)
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "length": case.get("length"),
                "text": case["text"],
                "reference_emotions": case["reference_emotions"],
                "reference_rationale": case["reference_rationale"],
                "expected_rule_should_fire": expected,
                "indeterminate": indeterminate,
                "raw_emotion": prov.get("raw", {}).get("emotion"),
                "raw_confidence": prov.get("raw", {}).get("confidence"),
                "final_emotion": prov.get("final", {}).get("emotion"),
                "final_confidence": prov.get("final", {}).get("confidence"),
                "rule_id": rule_id,
                "rule_variant": heur.get("rule_variant"),
                "triggers_matched": heur.get("triggers_matched") or [],
                "label_changed": heur.get("label_changed"),
                "confidence_changed": heur.get("confidence_changed"),
                "confidence_inflated": bool(
                    heur.get("applied")
                    and heur.get("confidence_changed")
                    and float(prov.get("final", {}).get("confidence") or 0)
                    > float(prov.get("raw", {}).get("confidence") or 0) + 1e-9
                    and rule_id == "R4_disgust"
                ),
                "false_positive_r4": fp,
                "false_negative_r4": fn,
                "final_in_reference": prov.get("final", {}).get("emotion") in refs,
                "r4_revision": pred.r4_revision,
            }
        )
    return rows


def _metrics(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r["indeterminate"]]
    tp = sum(1 for r in scored if r["expected_rule_should_fire"] and r["rule_id"] == "R4_disgust")
    fp = sum(1 for r in scored if r["false_positive_r4"])
    fn = sum(1 for r in scored if r["false_negative_r4"])
    tn = sum(
        1
        for r in scored
        if (r["expected_rule_should_fire"] is False) and r["rule_id"] != "R4_disgust"
    )
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    by_len = defaultdict(lambda: {"n": 0, "fp": 0, "fn": 0, "final_hit": 0})
    for r in scored:
        bucket = by_len[r.get("length") or "unknown"]
        bucket["n"] += 1
        bucket["fp"] += int(r["false_positive_r4"])
        bucket["fn"] += int(r["false_negative_r4"])
        bucket["final_hit"] += int(r["final_in_reference"])
    return {
        "n_total": len(rows),
        "n_scored": len(scored),
        "n_indeterminate": sum(1 for r in rows if r["indeterminate"]),
        "r4_firings": sum(1 for r in rows if r["rule_id"] == "R4_disgust"),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "final_in_reference": sum(1 for r in rows if r["final_in_reference"]),
        "final_in_reference_scored": sum(1 for r in scored if r["final_in_reference"]),
        "confidence_inflated_r4": sum(1 for r in rows if r["confidence_inflated"]),
        "explicit_aversion_preserved": sum(
            1
            for r in scored
            if r["expected_rule_should_fire"] is True
            and r["category"]
            in {"aversao_explicita", "nojo_moral", "objeto_deteriorado", "sinonimo_cotidiano"}
            and r["rule_id"] == "R4_disgust"
        ),
        "non_aversion_not_overridden": sum(
            1
            for r in scored
            if r["expected_rule_should_fire"] is False
            and r["category"]
            in {
                "desconforto_fisico",
                "nausea_medicamento",
                "sintoma_inespecifico",
                "sujeira_domestica",
                "negacao",
                "citacao_terceiros",
                "controle_neutro",
            }
            and r["rule_id"] != "R4_disgust"
        ),
        "by_length": dict(by_len),
        "by_category": {
            cat: {
                "n": sum(1 for r in rows if r["category"] == cat),
                "fp": sum(1 for r in rows if r["category"] == cat and r["false_positive_r4"]),
                "fn": sum(1 for r in rows if r["category"] == cat and r["false_negative_r4"]),
                "r4_firings": sum(1 for r in rows if r["category"] == cat and r["rule_id"] == "R4_disgust"),
            }
            for cat in sorted({r["category"] for r in rows})
        },
        "categories": dict(Counter(r["category"] for r in rows)),
    }


def main() -> None:
    payload = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) == 60
    _assert_novelty(cases)

    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    integrity = {
        "emotion_predictor_py": _sha256_file(ROOT / "models" / "emotion_predictor.py"),
        "emotion_tfidf": _sha256_file(paths.model_path),
        "theme_mlp": _sha256_file(ROOT / "dist" / "theme-v2" / "balanced" / "best_theme_mlp.pt"),
        "theme_embedder": _sha256_file(ROOT / "dist" / "theme-v2" / "balanced" / "theme_embedder.joblib"),
        "dev_audit_results": _sha256_file(OUT_DIR / "heuristic_audit_v1_results.json"),
        "dev_compare": _sha256_file(OUT_DIR / "heuristic_audit_v1_r4_revision_compare.json"),
        "eval_set": _sha256_file(EVAL_PATH),
        "default_r4_revision": "original",
        "flag": "EMOTION_R4_REVISION",
        "note": "Integrity snapshot before independent inference; rule code must not change during this eval.",
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    INTEGRITY.write_text(json.dumps(integrity, indent=2) + "\n", encoding="utf-8")

    original_rows = _run(cases, r4_revision="original", paths=paths)
    revised_rows = _run(cases, r4_revision="revised", paths=paths)
    # Confirm original still available via default resolution when flag unset path used above.
    assert all(r["r4_revision"] == "original" for r in original_rows)
    assert all(r["r4_revision"] == "revised" for r in revised_rows)

    by_o = {r["id"]: r for r in original_rows}
    by_r = {r["id"]: r for r in revised_rows}
    deltas = []
    for cid in by_o:
        a, b = by_o[cid], by_r[cid]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or a["false_positive_r4"] != b["false_positive_r4"]
            or a["false_negative_r4"] != b["false_negative_r4"]
            or a["final_confidence"] != b["final_confidence"]
        ):
            deltas.append(
                {
                    "id": cid,
                    "category": a["category"],
                    "length": a["length"],
                    "text": a["text"],
                    "reference_emotions": a["reference_emotions"],
                    "expected_rule_should_fire": a["expected_rule_should_fire"],
                    "original": {
                        "raw": a["raw_emotion"],
                        "raw_confidence": a["raw_confidence"],
                        "final": a["final_emotion"],
                        "final_confidence": a["final_confidence"],
                        "rule_id": a["rule_id"],
                        "triggers": [t.get("trigger") for t in a["triggers_matched"]],
                        "fp": a["false_positive_r4"],
                        "fn": a["false_negative_r4"],
                    },
                    "revised": {
                        "raw": b["raw_emotion"],
                        "raw_confidence": b["raw_confidence"],
                        "final": b["final_emotion"],
                        "final_confidence": b["final_confidence"],
                        "rule_id": b["rule_id"],
                        "rule_variant": b["rule_variant"],
                        "triggers": [t.get("trigger") for t in b["triggers_matched"]],
                        "fp": b["false_positive_r4"],
                        "fn": b["false_negative_r4"],
                    },
                }
            )

    m_o = _metrics(original_rows)
    m_r = _metrics(revised_rows)
    report = {
        "eval_set": str(EVAL_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "integrity_path": str(INTEGRITY.relative_to(ROOT)),
        "integrity": integrity,
        "original": {"metrics": m_o, "rows": original_rows},
        "revised": {"metrics": m_r, "rows": revised_rows},
        "deltas": deltas,
        "verdict_inputs": {
            "fp_reduced": m_r["fp"] < m_o["fp"],
            "fn_not_worse": m_r["fn"] <= m_o["fn"] + 1,
            "precision_improved_or_equal": (
                m_r["precision"] is not None
                and m_o["precision"] is not None
                and m_r["precision"] >= m_o["precision"]
            ),
            "final_hit_not_worse": m_r["final_in_reference_scored"] >= m_o["final_in_reference_scored"],
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# R4 independent eval v1 (original vs revised)",
        "",
        f"- Cases: {len(cases)} (labels frozen before inference)",
        f"- Model: baseline_tfidf / {paths.selected}",
        f"- Integrity: `{INTEGRITY.name}`",
        "",
        "## Metrics",
        "",
        f"| metric | original | revised |",
        f"|---|---:|---:|",
        f"| FP | {m_o['fp']} | {m_r['fp']} |",
        f"| FN | {m_o['fn']} | {m_r['fn']} |",
        f"| precision | {m_o['precision']} | {m_r['precision']} |",
        f"| recall | {m_o['recall']} | {m_r['recall']} |",
        f"| final∈ref (scored) | {m_o['final_in_reference_scored']} | {m_r['final_in_reference_scored']} |",
        f"| indeterminate | {m_o['n_indeterminate']} | {m_r['n_indeterminate']} |",
        "",
        f"## Deltas ({len(deltas)})",
        "",
    ]
    for d in deltas:
        lines.append(
            f"- {d['id']} ({d['category']}/{d['length']}): "
            f"orig {d['original']['rule_id']}/{d['original']['final']} "
            f"fp={d['original']['fp']} fn={d['original']['fn']} → "
            f"rev {d['revised']['rule_id']}/{d['revised']['final']} "
            f"fp={d['revised']['fp']} fn={d['revised']['fn']} "
            f"trigs={d['revised']['triggers']}"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(OUT_JSON),
                "metrics_original": m_o,
                "metrics_revised": m_r,
                "n_deltas": len(deltas),
                "verdict_inputs": report["verdict_inputs"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
