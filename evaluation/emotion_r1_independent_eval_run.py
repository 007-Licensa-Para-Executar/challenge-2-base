#!/usr/bin/env python3
"""Independent R1 evaluation: original vs revised on frozen labels (single shot).

Locks R3 and R4 to original. Does not modify rules. Writes under dist/emotion-v2/holdout_eval/.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from models.emotion_artifacts import resolve_emotion_artifact_paths
from models.emotion_predictor import EmotionDiaryPredictor, resolve_r1_revision

ROOT = Path(__file__).resolve().parents[1]
EVAL_PATH = Path(__file__).with_name("emotion_r1_independent_eval_v1.json")
AUDIT_PATH = Path(__file__).with_name("emotion_heuristic_audit_v1.json")
HOLDOUT_PATH = Path(__file__).with_name("emotion_holdout_v2.json")
R3_INDEP_PATH = Path(__file__).with_name("emotion_r3_independent_eval_v1.json")
R4_INDEP_PATH = Path(__file__).with_name("emotion_r4_independent_eval_v1.json")
OUT_DIR = ROOT / "dist" / "emotion-v2" / "holdout_eval"
OUT_JSON = OUT_DIR / "r1_independent_eval_v1_compare.json"
OUT_MD = OUT_DIR / "r1_independent_eval_v1_compare.md"
INTEGRITY = OUT_DIR / "r1_independent_eval_v1_integrity.json"

DEV_TEST_FILES = (
    ROOT / "tests" / "test_emotion_r1_revised.py",
    ROOT / "tests" / "test_emotion_r3_revised.py",
    ROOT / "tests" / "test_emotion_r4_revised.py",
    ROOT / "tests" / "test_emotion_heuristic_audit_freeze.py",
    ROOT / "tests" / "test_emotion_provenance.py",
)

UNEQUIVOCAL = {
    "raiva_explicita",
    "irritacao",
    "hostilidade_dirigida",
    "indignacao",
}
IMPLICIT = {"hostilidade_implicita"}
NEG_CIT = {"negacao", "citacao_terceiros", "filme_livro"}
TECH_FIG_DAILY = {"uso_tecnico", "figurado", "reclamacao_cotidiana", "discordancia_sem_raiva", "controle_neutro"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dev_forbidden_texts() -> set[str]:
    texts: set[str] = set()
    for path in DEV_TEST_FILES:
        if not path.exists():
            continue
        texts |= set(re.findall(r'\.predict\("([^"]+)"\)', path.read_text(encoding="utf-8")))
    return {t.strip() for t in texts}


def _assert_novelty(cases: list[dict]) -> None:
    audit = {c["text"].strip() for c in json.loads(AUDIT_PATH.read_text(encoding="utf-8"))["cases"]}
    holdout = {
        str(i.get("text") or "").strip()
        for i in json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))
        if isinstance(i, dict)
    }
    r3 = {c["text"].strip() for c in json.loads(R3_INDEP_PATH.read_text(encoding="utf-8"))["cases"]}
    r4 = {c["text"].strip() for c in json.loads(R4_INDEP_PATH.read_text(encoding="utf-8"))["cases"]}
    forbidden = audit | holdout | r3 | r4 | _dev_forbidden_texts()
    texts = [c["text"].strip() for c in cases]
    assert len(texts) == len(set(texts)), "duplicate texts in independent set"
    overlap = [t for t in texts if t in forbidden]
    assert not overlap, f"overlap with prior sets: {overlap[:3]}"


def _classify_error(case: dict, row: dict) -> str | None:
    if case["expected_rule_should_fire"] is None:
        return None
    refs = set(case["reference_emotions"] or [])
    raw_ok = row["raw_emotion"] in refs
    final_ok = row["final_in_reference"]
    fired = row["rule_id"] == "R1_hostility"
    should = bool(case["expected_rule_should_fire"])
    if row["false_positive_r1"]:
        return "heuristic_introduced_error"
    if row["false_negative_r1"]:
        return "heuristic_missed_needed_intervention"
    if should and fired and final_ok and not raw_ok:
        return "heuristic_corrected_network"
    if (not should) and (not fired) and (not raw_ok) and (not final_ok):
        return "network_error_no_heuristic"
    if (not should) and (not fired):
        return "heuristic_abstained_ok"
    if should and fired:
        return "heuristic_applied_ok"
    return "other"


def _run(cases: list[dict], *, r1_revision: str, paths) -> list[dict]:
    pred = EmotionDiaryPredictor(
        model_path=paths.model_path,
        allow_contingency_fallback=False,
        model_profile=paths.selected,
        validate_pipeline=True,
        r1_revision=r1_revision,
        r3_revision="original",
        r4_revision="original",
    )
    assert pred.r1_revision == r1_revision
    assert pred.r3_revision == "original"
    assert pred.r4_revision == "original"
    rows = []
    for case in cases:
        out = pred.predict(case["text"])
        prov = out.emotion_provenance or {}
        heur = prov.get("heuristics") or {}
        rule_id = heur.get("rule_id")
        expected = case["expected_rule_should_fire"]
        indeterminate = expected is None
        fired = rule_id == "R1_hostility"
        refs = set(case["reference_emotions"] or [])
        fp = (expected is False) and fired
        fn = (expected is True) and (not fired)
        row = {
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
                and rule_id == "R1_hostility"
            ),
            "false_positive_r1": fp,
            "false_negative_r1": fn,
            "final_in_reference": prov.get("final", {}).get("emotion") in refs,
            "raw_in_reference": prov.get("raw", {}).get("emotion") in refs,
            "r1_revision": pred.r1_revision,
            "r3_revision": pred.r3_revision,
            "r4_revision": pred.r4_revision,
        }
        row["error_tag"] = _classify_error(case, row)
        rows.append(row)
    return rows


def _metrics(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r["indeterminate"]]
    tp = sum(1 for r in scored if r["expected_rule_should_fire"] and r["rule_id"] == "R1_hostility")
    fp = sum(1 for r in scored if r["false_positive_r1"])
    fn = sum(1 for r in scored if r["false_negative_r1"])
    tn = sum(
        1
        for r in scored
        if (r["expected_rule_should_fire"] is False) and r["rule_id"] != "R1_hostility"
    )
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    by_len: dict[str, dict] = defaultdict(lambda: {"n": 0, "fp": 0, "fn": 0, "final_hit": 0})
    for r in scored:
        b = by_len[r.get("length") or "unknown"]
        b["n"] += 1
        b["fp"] += int(r["false_positive_r1"])
        b["fn"] += int(r["false_negative_r1"])
        b["final_hit"] += int(r["final_in_reference"])
    return {
        "n_total": len(rows),
        "n_scored": len(scored),
        "n_indeterminate": sum(1 for r in rows if r["indeterminate"]),
        "r1_firings": sum(1 for r in rows if r["rule_id"] == "R1_hostility"),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "final_in_reference": sum(1 for r in rows if r["final_in_reference"]),
        "final_in_reference_scored": sum(1 for r in scored if r["final_in_reference"]),
        "confidence_inflated_r1": sum(1 for r in rows if r["confidence_inflated"]),
        "unequivocal_hostility_preserved": sum(
            1
            for r in scored
            if r["category"] in UNEQUIVOCAL
            and r["expected_rule_should_fire"] is True
            and r["rule_id"] == "R1_hostility"
        ),
        "unequivocal_hostility_expected": sum(
            1
            for r in scored
            if r["category"] in UNEQUIVOCAL and r["expected_rule_should_fire"] is True
        ),
        "implicit_hostility_detected": sum(
            1
            for r in scored
            if r["category"] in IMPLICIT
            and r["expected_rule_should_fire"] is True
            and r["rule_id"] == "R1_hostility"
        ),
        "implicit_hostility_expected": sum(
            1 for r in scored if r["category"] in IMPLICIT and r["expected_rule_should_fire"] is True
        ),
        "negation_citation_clean": sum(
            1
            for r in scored
            if r["category"] in NEG_CIT
            and r["expected_rule_should_fire"] is False
            and r["rule_id"] != "R1_hostility"
        ),
        "tech_fig_daily_clean": sum(
            1
            for r in scored
            if r["category"] in TECH_FIG_DAILY
            and r["expected_rule_should_fire"] is False
            and r["rule_id"] != "R1_hostility"
        ),
        "error_tags": dict(Counter(r["error_tag"] for r in scored if r["error_tag"])),
        "by_length": dict(by_len),
        "by_category": {
            cat: {
                "n": sum(1 for r in rows if r["category"] == cat),
                "fp": sum(1 for r in rows if r["category"] == cat and r["false_positive_r1"]),
                "fn": sum(1 for r in rows if r["category"] == cat and r["false_negative_r1"]),
                "r1_firings": sum(
                    1 for r in rows if r["category"] == cat and r["rule_id"] == "R1_hostility"
                ),
                "final_hit": sum(1 for r in rows if r["category"] == cat and r["final_in_reference"]),
            }
            for cat in sorted({r["category"] for r in rows})
        },
        "categories": dict(Counter(r["category"] for r in rows)),
    }


def main() -> None:
    payload = json.loads(EVAL_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"]
    assert len(cases) == 60
    assert payload.get("label_frozen_before_inference") is True
    _assert_novelty(cases)
    assert resolve_r1_revision("") == "original"

    paths = resolve_emotion_artifact_paths(env={"EMOTION_MODEL_PROFILE": "baseline_tfidf"})
    src = (ROOT / "models" / "emotion_predictor.py").read_text(encoding="utf-8")
    start = src.index("HOSTILITY_REVISED_CORE_TRIGGERS")
    end = src.index("\ndef build_emotion_provenance")
    integrity = {
        "emotion_predictor_py": _sha256_file(ROOT / "models" / "emotion_predictor.py"),
        "r1_revised_helpers_sha256": hashlib.sha256(src[start:end].encode()).hexdigest(),
        "emotion_tfidf": _sha256_file(paths.model_path),
        "theme_mlp": _sha256_file(ROOT / "dist" / "theme-v2" / "balanced" / "best_theme_mlp.pt"),
        "theme_embedder": _sha256_file(
            ROOT / "dist" / "theme-v2" / "balanced" / "theme_embedder.joblib"
        ),
        "dev_audit_results": _sha256_file(OUT_DIR / "heuristic_audit_v1_results.json"),
        "dev_r1_compare": _sha256_file(OUT_DIR / "heuristic_audit_v1_r1_revision_compare.json"),
        "r3_independent_compare": _sha256_file(OUT_DIR / "r3_independent_eval_v1_compare.json"),
        "r4_independent_compare": _sha256_file(OUT_DIR / "r4_independent_eval_v1_compare.json"),
        "eval_set": _sha256_file(EVAL_PATH),
        "default_r1_revision": "original",
        "r3_locked_for_eval": "original",
        "r4_locked_for_eval": "original",
        "flag": "EMOTION_R1_REVISION",
        "note": "Integrity before independent R1 inference; rule code must not change during this eval.",
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    INTEGRITY.write_text(json.dumps(integrity, indent=2) + "\n", encoding="utf-8")

    original_rows = _run(cases, r1_revision="original", paths=paths)
    revised_rows = _run(cases, r1_revision="revised", paths=paths)

    by_o = {r["id"]: r for r in original_rows}
    by_r = {r["id"]: r for r in revised_rows}
    deltas = []
    chain_releases = []
    later_rule_emotion_changes = []
    for cid, a in by_o.items():
        b = by_r[cid]
        if (
            a["rule_id"] != b["rule_id"]
            or a["final_emotion"] != b["final_emotion"]
            or a["false_positive_r1"] != b["false_positive_r1"]
            or a["false_negative_r1"] != b["false_negative_r1"]
            or a["final_confidence"] != b["final_confidence"]
        ):
            deltas.append(
                {
                    "id": cid,
                    "category": a["category"],
                    "length": a["length"],
                    "text": a["text"],
                    "reference_emotions": a["reference_emotions"],
                    "reference_rationale": a["reference_rationale"],
                    "expected_rule_should_fire": a["expected_rule_should_fire"],
                    "original": {
                        "raw": a["raw_emotion"],
                        "raw_confidence": a["raw_confidence"],
                        "final": a["final_emotion"],
                        "final_confidence": a["final_confidence"],
                        "rule_id": a["rule_id"],
                        "triggers": [t.get("trigger") for t in a["triggers_matched"]],
                        "fp": a["false_positive_r1"],
                        "fn": a["false_negative_r1"],
                        "error_tag": a["error_tag"],
                    },
                    "revised": {
                        "raw": b["raw_emotion"],
                        "raw_confidence": b["raw_confidence"],
                        "final": b["final_emotion"],
                        "final_confidence": b["final_confidence"],
                        "rule_id": b["rule_id"],
                        "rule_variant": b["rule_variant"],
                        "triggers": [t.get("trigger") for t in b["triggers_matched"]],
                        "fp": b["false_positive_r1"],
                        "fn": b["false_negative_r1"],
                        "error_tag": b["error_tag"],
                    },
                }
            )
        if a["rule_id"] == "R1_hostility" and b["rule_id"] not in {None, "R1_hostility"}:
            chain_releases.append(
                {
                    "id": cid,
                    "category": a["category"],
                    "from_r1_to": b["rule_id"],
                    "raw": b["raw_emotion"],
                    "final": b["final_emotion"],
                    "text": a["text"],
                    "note": "R1 abstained; later heuristic fired (chain release).",
                }
            )
        if (
            a["rule_id"] == "R1_hostility"
            and b["rule_id"] != "R1_hostility"
            and a["final_emotion"] != b["final_emotion"]
            and b["rule_id"] is not None
        ):
            later_rule_emotion_changes.append(
                {
                    "id": cid,
                    "category": a["category"],
                    "original_final": a["final_emotion"],
                    "revised_rule_id": b["rule_id"],
                    "revised_final": b["final_emotion"],
                    "raw": b["raw_emotion"],
                    "text": a["text"],
                }
            )

    m_o = _metrics(original_rows)
    m_r = _metrics(revised_rows)
    report = {
        "eval_set": str(EVAL_PATH.relative_to(ROOT)),
        "model_profile": paths.selected,
        "r3_locked": "original",
        "r4_locked": "original",
        "integrity_path": str(INTEGRITY.relative_to(ROOT)),
        "integrity": integrity,
        "original": {"metrics": m_o, "rows": original_rows},
        "revised": {"metrics": m_r, "rows": revised_rows},
        "deltas": deltas,
        "chain_releases": chain_releases,
        "later_rule_emotion_changes": later_rule_emotion_changes,
        "verdict_inputs": {
            "fp_reduced": m_r["fp"] < m_o["fp"],
            "fn_not_worse": m_r["fn"] <= m_o["fn"] + 1,
            "fn_not_increased": m_r["fn"] <= m_o["fn"],
            "precision_improved_or_equal": (
                m_r["precision"] is not None
                and m_o["precision"] is not None
                and m_r["precision"] >= m_o["precision"]
            ),
            "unequivocal_preserved": m_r["unequivocal_hostility_preserved"]
            >= m_o["unequivocal_hostility_preserved"],
            "final_hit_not_regressed_hard": m_r["final_in_reference_scored"]
            >= m_o["final_in_reference_scored"] - 2,
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# R1 independent eval v1 (original vs revised; R3/R4 locked original)",
        "",
        f"- Cases: {len(cases)}",
        f"- FP {m_o['fp']} → {m_r['fp']}",
        f"- FN {m_o['fn']} → {m_r['fn']}",
        f"- precision {m_o['precision']} → {m_r['precision']}",
        f"- recall {m_o['recall']} → {m_r['recall']}",
        f"- final∈ref scored {m_o['final_in_reference_scored']} → {m_r['final_in_reference_scored']}",
        f"- firings {m_o['r1_firings']} → {m_r['r1_firings']}",
        (f"- unequivocal preserved {m_o['unequivocal_hostility_preserved']}/"
        f"{m_o['unequivocal_hostility_expected']} → "
        f"{m_r['unequivocal_hostility_preserved']}/{m_r['unequivocal_hostility_expected']}"),
        (f"- implicit detected {m_o['implicit_hostility_detected']}/"
        f"{m_o['implicit_hostility_expected']} → "
        f"{m_r['implicit_hostility_detected']}/{m_r['implicit_hostility_expected']}"),
        f"- chain releases: {len(chain_releases)}",
        f"- later-rule emotion changes: {len(later_rule_emotion_changes)}",
        "",
        f"## Deltas ({len(deltas)})",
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
    if later_rule_emotion_changes:
        lines.extend(["", "## Later-rule emotion changes", ""])
        for item in later_rule_emotion_changes:
            lines.append(
                f"- {item['id']}: {item['original_final']} → "
                f"{item['revised_rule_id']}/{item['revised_final']} (raw={item['raw']})"
            )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "wrote": str(OUT_JSON),
                "metrics_original": m_o,
                "metrics_revised": m_r,
                "n_deltas": len(deltas),
                "chain_releases": chain_releases,
                "later_rule_emotion_changes": later_rule_emotion_changes,
                "verdict_inputs": report["verdict_inputs"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
