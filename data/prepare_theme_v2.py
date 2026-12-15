"""Preparação reproduzível do corpus theme-v2 (sem treinar a MLP).

- Filtra `real_diaries.json` com `forca_regra >= 2` (rótulos heurísticos).
- Gera/carrega sintético v2 offline.
- Deduplica, faz split por grupos e grava artefatos em `data/prepared/theme_v2/`.
- Produz auditoria estratificada dos rótulos reais.
- Não escreve em `dist/` (reserva `dist/theme-v2/` apenas para treinos futuros).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from data.fetch_real_dataset import classify_text
from data.split import stratified_split_dataset
from data.synthetic_generator import get_boundary_rows
from data.synthetic_v2 import generate_synthetic_dataset_v2, length_overlap_report
from data.taxonomy import CLASSES, SAFEGUARD_CLASS

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
REAL_PATH = ROOT / "data" / "real_diaries.json"
SYN_V1_PATH = ROOT / "data" / "synthetic" / "synthetic_diaries.json"
SYN_V2_PATH = ROOT / "data" / "synthetic" / "synthetic_diaries_v2.json"
PREPARED_DIR = ROOT / "data" / "prepared" / "theme_v2"
HOLDOUT_PATH = ROOT / "evaluation" / "theme_holdout_v2.json"
SHORT_MAX_CHARS = 150
MIN_FORCA_REGRA = 2
REFERENCE_STATUS = (
    "heuristic automatic labels (forca_regra>=2); not clinically validated; "
    "experimental reference for theme-v2 training only"
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _text_hash(text: str) -> str:
    return hashlib.sha256(_normalize_text(text).encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _relpath(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def load_json_list(path: Path) -> list[dict[str, Any]]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Dataset deve ser lista não vazia: {path}")
    return rows


def filter_real_rows(
    rows: list[dict[str, Any]],
    min_forca: int = MIN_FORCA_REGRA,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Mantém apenas relatos com força de regra suficiente."""
    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for row in rows:
        strength = int(row.get("forca_regra", 0))
        item = {
            **row,
            "id": str(row["id"]),
            "texto": row["texto"],
            "macro_tema": row["macro_tema"],
            "source_kind": "real_heuristic",
            "reference_status": REFERENCE_STATUS,
            "char_count": len(row["texto"]),
            "length_bin": "short" if len(row["texto"]) < SHORT_MAX_CHARS else "long",
            "text_hash": _text_hash(row["texto"]),
        }
        if not item.get("group_id"):
            item["group_id"] = f"real_group_{item['id']}"
        if strength >= min_forca and item["macro_tema"] in CLASSES:
            included.append(item)
        else:
            excluded.append(
                {
                    "id": item["id"],
                    "macro_tema": item["macro_tema"],
                    "forca_regra": strength,
                    "revisar_manual": bool(row.get("revisar_manual")),
                }
            )
    summary = {
        "min_forca_regra": min_forca,
        "input_n": len(rows),
        "included_n": len(included),
        "excluded_n": len(excluded),
        "included_by_class": dict(Counter(r["macro_tema"] for r in included)),
        "excluded_by_class": dict(Counter(r["macro_tema"] for r in excluded)),
        "reference_status": REFERENCE_STATUS,
    }
    return included, summary


def audit_real_labels(
    rows: list[dict[str, Any]],
    sample_per_class: int = 12,
    seed: int = 42,
) -> dict[str, Any]:
    """Auditoria estratificada: reconferência por `classify_text` + conflitos."""
    import random

    rng = random.Random(seed)
    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_class[row["macro_tema"]].append(row)

    sampled: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    multi_signal: list[dict[str, Any]] = []

    for cls in CLASSES:
        pool = list(by_class.get(cls, []))
        rng.shuffle(pool)
        for row in pool[:sample_per_class]:
            predicted, strength = classify_text(row["texto"])
            entry = {
                "id": row["id"],
                "stored_label": row["macro_tema"],
                "recomputed_label": predicted,
                "recomputed_forca": strength,
                "stored_forca": int(row.get("forca_regra", -1)),
                "char_count": len(row["texto"]),
                "agree": predicted == row["macro_tema"],
            }
            sampled.append(entry)
            if not entry["agree"]:
                conflicts.append(entry)

    # Varredura completa de conflitos stored vs recompute (não só amostra).
    full_conflicts = []
    for row in rows:
        predicted, strength = classify_text(row["texto"])
        if predicted != row["macro_tema"]:
            full_conflicts.append(
                {
                    "id": row["id"],
                    "stored_label": row["macro_tema"],
                    "recomputed_label": predicted,
                    "recomputed_forca": strength,
                    "stored_forca": int(row.get("forca_regra", -1)),
                }
            )

    # Sinais multi-classe grosseiros (palavras de mais de um domínio).
    domain_kw = {
        "autopercepcao": re.compile(r"vergonha|incapaz|autocr[ií]tica|fraude|insegur", re.IGNORECASE),
        "vinculos": re.compile(r"m[aã]e|pai|namor|fam[ií]lia|amig|briga|ci[uú]me", re.IGNORECASE),
        "desempenho": re.compile(r"trabalh|prazo|prova|chefe|meta|faculdade|d[ií]vida", re.IGNORECASE),
        "fisico": re.compile(r"sono|ins[oô]nia|dor|taquicardia|est[oô]mago|cansa[cç]o", re.IGNORECASE),
        "rupturas": re.compile(r"luto|morreu|falec|vel[oó]rio|saudade d", re.IGNORECASE),
    }
    for row in rows:
        hits = [cls for cls, rx in domain_kw.items() if rx.search(row["texto"])]
        if len(hits) >= 2:
            multi_signal.append(
                {
                    "id": row["id"],
                    "stored_label": row["macro_tema"],
                    "keyword_hits": hits,
                    "char_count": len(row["texto"]),
                }
            )

    agreement = sum(1 for e in sampled if e["agree"])
    return {
        "reference_status": REFERENCE_STATUS,
        "sample_per_class": sample_per_class,
        "sampled_n": len(sampled),
        "sampled_agreement_rate": round(agreement / max(len(sampled), 1), 4),
        "sampled_conflicts": conflicts,
        "full_recompute_conflicts_n": len(full_conflicts),
        "full_recompute_conflicts": full_conflicts[:100],
        "multi_signal_n": len(multi_signal),
        "multi_signal_examples": multi_signal[:50],
        "note": (
            "Rótulos do real são heurísticos (regras lexicais). Conflitos entre "
            "macro_tema armazenado e classify_text() indicam ambiguidade ou "
            "deriva da regra; não substituem revisão clínica."
        ),
    }


def annotate_synth_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        text = row["texto"]
        out.append(
            {
                **row,
                "id": str(row["id"]),
                "source_kind": "synthetic_v2",
                "reference_status": "synthetic unreviewed templates (theme-v2)",
                "char_count": len(text),
                "length_bin": row.get("length_bin")
                or ("short" if len(text) < SHORT_MAX_CHARS else "long"),
                "text_hash": _text_hash(text),
                "group_id": row.get("group_id") or f"syn_group_{row['id']}",
            }
        )
    return out


def annotate_boundary_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        text = row["texto"]
        out.append(
            {
                **row,
                "id": str(row["id"]),
                "source_kind": "boundary_v1_reused",
                "reference_status": "synthetic boundary hard-negatives unreviewed",
                "char_count": len(text),
                "length_bin": "short" if len(text) < SHORT_MAX_CHARS else "long",
                "text_hash": _text_hash(text),
                "dataset_version": "theme_v2",
            }
        )
    return out


def deduplicate_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Remove textos normalizados duplicados; descarta grupos com rótulos conflitantes."""
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_hash[row["text_hash"]].append(row)

    kept: list[dict[str, Any]] = []
    dropped_dupes = 0
    dropped_conflicts = 0
    conflict_examples: list[dict[str, Any]] = []

    for text_hash, group in by_hash.items():
        labels = {r["macro_tema"] for r in group}
        if len(labels) > 1:
            dropped_conflicts += len(group)
            if len(conflict_examples) < 20:
                conflict_examples.append(
                    {
                        "text_hash": text_hash,
                        "ids": [r["id"] for r in group],
                        "labels": sorted(labels),
                    }
                )
            continue
        # Preferir real > synth > boundary; depois menor id.
        priority = {"real_heuristic": 0, "synthetic_v2": 1, "boundary_v1_reused": 2}
        group_sorted = sorted(
            group,
            key=lambda r: (priority.get(r.get("source_kind", ""), 9), r["id"]),
        )
        kept.append(group_sorted[0])
        dropped_dupes += len(group) - 1

    report = {
        "input_n": len(rows),
        "kept_n": len(kept),
        "dropped_exact_duplicates": dropped_dupes,
        "dropped_label_conflicts": dropped_conflicts,
        "conflict_examples": conflict_examples,
    }
    return kept, report


def assert_holdout_disjoint(corpus: list[dict[str, Any]], holdout_path: Path) -> dict[str, Any]:
    if not holdout_path.exists():
        return {"status": "missing_holdout", "path": str(holdout_path)}
    holdout = load_json_list(holdout_path)
    corpus_hashes = {r["text_hash"] for r in corpus}
    corpus_ids = {r["id"] for r in corpus}
    overlaps = []
    for row in holdout:
        th = row.get("text_hash") or _text_hash(row["texto"])
        if row.get("id") in corpus_ids or th in corpus_hashes:
            overlaps.append(row.get("id"))
    if overlaps:
        raise ValueError(f"Holdout vaza para o corpus de treino: {overlaps[:10]}")
    return {
        "status": "ok",
        "holdout_n": len(holdout),
        "overlap_n": 0,
        "note": (
            "Holdout é congelado para relatório. NÃO usar para escolher "
            "hiperparâmetros nem o vencedor none vs balanced (usar validação)."
        ),
    }


def corpus_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_class = Counter(r["macro_tema"] for r in rows)
    by_source = Counter(r.get("source_kind", "unknown") for r in rows)
    lengths = [r["char_count"] for r in rows]
    short_n = sum(1 for n in lengths if n < SHORT_MAX_CHARS)
    per_class_length = length_overlap_report(rows, short_max=SHORT_MAX_CHARS)
    clinical_short_shares = {
        cls: per_class_length[cls].get("short_share", 0.0)
        for cls in CLASSES
        if cls != SAFEGUARD_CLASS and per_class_length.get(cls, {}).get("n")
    }
    outros = per_class_length.get(SAFEGUARD_CLASS, {})
    return {
        "n": len(rows),
        "by_class": dict(by_class),
        "by_source": dict(by_source),
        "char_mean": round(sum(lengths) / max(len(lengths), 1), 1),
        "char_min": min(lengths) if lengths else 0,
        "char_max": max(lengths) if lengths else 0,
        "short_lt": SHORT_MAX_CHARS,
        "short_share": round(short_n / max(len(lengths), 1), 3),
        "length_by_class": per_class_length,
        "clinical_short_shares": clinical_short_shares,
        "outros_long_share": outros.get("long_share"),
        "length_shortcut_broken": bool(
            clinical_short_shares
            and min(clinical_short_shares.values()) >= 0.15
            and (outros.get("long_share") or 0) >= 0.25
        ),
    }


def prepare_theme_v2(
    *,
    regenerate_synth: bool = True,
    include_boundary: bool = True,
    seed: int = 42,
    prepared_dir: Path = PREPARED_DIR,
    dry_run_stats: bool = False,
) -> dict[str, Any]:
    if not REAL_PATH.exists():
        raise FileNotFoundError(REAL_PATH)
    if SYN_V1_PATH.exists():
        # Garantia explícita: não alteramos o arquivo v1.
        syn_v1_before = SYN_V1_PATH.stat().st_mtime_ns
    else:
        syn_v1_before = None

    real_all = load_json_list(REAL_PATH)
    real_rows, real_filter = filter_real_rows(real_all)
    audit = audit_real_labels(real_rows, seed=seed)

    if regenerate_synth or not SYN_V2_PATH.exists():
        synth_raw = generate_synthetic_dataset_v2(output_path=SYN_V2_PATH, seed=seed)
    else:
        synth_raw = load_json_list(SYN_V2_PATH)
    synth_rows = annotate_synth_rows(synth_raw)

    boundary_rows = annotate_boundary_rows(get_boundary_rows()) if include_boundary else []

    merged = real_rows + synth_rows + boundary_rows
    deduped, dedupe_report = deduplicate_rows(merged)
    holdout_check = assert_holdout_disjoint(deduped, HOLDOUT_PATH)

    train, val, test = stratified_split_dataset(
        deduped,
        label_key="macro_tema",
        random_state=seed,
    )

    stats = {
        "reference_status": REFERENCE_STATUS,
        "seed": seed,
        "short_max_chars": SHORT_MAX_CHARS,
        "real_filter": real_filter,
        "dedupe": dedupe_report,
        "holdout_check": holdout_check,
        "corpus": corpus_stats(deduped),
        "splits": {
            "train": corpus_stats(train),
            "validation": corpus_stats(val),
            "test": corpus_stats(test),
        },
        "artifact_policy": {
            "v1_dist_untouched": True,
            "v2_train_output_dir": "dist/theme-v2/{none,balanced}/",
            "prepared_dir": _relpath(prepared_dir),
            "selection_policy": (
                "Escolher none vs balanced APENAS pela validação; "
                "holdout é relatório congelado e não entra na seleção."
            ),
        },
    }

    if syn_v1_before is not None and SYN_V1_PATH.stat().st_mtime_ns != syn_v1_before:
        raise RuntimeError("synthetic_diaries.json (v1) foi modificado; abortando.")

    if dry_run_stats:
        return stats

    prepared_dir.mkdir(parents=True, exist_ok=True)
    _write_json(prepared_dir / "real_included.json", real_rows)
    _write_json(prepared_dir / "real_filter_summary.json", real_filter)
    _write_json(prepared_dir / "audit_real_labels.json", audit)
    _write_json(prepared_dir / "corpus.json", deduped)
    _write_json(prepared_dir / "train.json", train)
    _write_json(prepared_dir / "validation.json", val)
    _write_json(prepared_dir / "test.json", test)
    _write_json(prepared_dir / "stats.json", stats)
    _write_json(
        prepared_dir / "split_manifest.json",
        {
            "seed": seed,
            "reference_status": REFERENCE_STATUS,
            "classes": list(CLASSES),
            "selection_policy": stats["artifact_policy"]["selection_policy"],
            "splits": {
                "train": [{"id": r["id"], "group_id": r["group_id"], "macro_tema": r["macro_tema"], "source_kind": r["source_kind"]} for r in train],
                "validation": [{"id": r["id"], "group_id": r["group_id"], "macro_tema": r["macro_tema"], "source_kind": r["source_kind"]} for r in val],
                "test": [{"id": r["id"], "group_id": r["group_id"], "macro_tema": r["macro_tema"], "source_kind": r["source_kind"]} for r in test],
            },
        },
    )
    prepared_rel = _relpath(prepared_dir)
    _write_json(
        prepared_dir / "train_paths.json",
        {
            "note": "Use estes caminhos no treino futuro; NÃO sobrescrever dist/ da v1.",
            "data_path": f"{prepared_rel}/corpus.json",
            "preferred_split_files": {
                "train": f"{prepared_rel}/train.json",
                "validation": f"{prepared_rel}/validation.json",
                "test": f"{prepared_rel}/test.json",
            },
            "commands": {
                "none": (
                    "uv run python -m models.train --embedder sbert --class-weight none "
                    f"--data-path {prepared_rel}/corpus.json "
                    f"--pre-split-dir {prepared_rel} "
                    "--dist-dir dist/theme-v2/none --no-boundary --seed 42"
                ),
                "balanced": (
                    "uv run python -m models.train --embedder sbert --class-weight balanced "
                    f"--data-path {prepared_rel}/corpus.json "
                    f"--pre-split-dir {prepared_rel} "
                    "--dist-dir dist/theme-v2/balanced --no-boundary --seed 42"
                ),
                "select_on_validation_only": (
                    "uv run python -m evaluation.theme_v2_eval "
                    "--select-on validation "
                    "--holdout-report-only"
                ),
            },
        },
    )
    logger.info("Preparação theme-v2 concluída em %s", prepared_dir)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepara corpus theme-v2 (sem treinar MLP)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-regenerate-synth", action="store_true")
    parser.add_argument("--no-boundary", action="store_true")
    parser.add_argument("--dry-run-stats", action="store_true")
    parser.add_argument("--prepared-dir", default=str(PREPARED_DIR))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    stats = prepare_theme_v2(
        regenerate_synth=not args.no_regenerate_synth,
        include_boundary=not args.no_boundary,
        seed=args.seed,
        prepared_dir=Path(args.prepared_dir),
        dry_run_stats=args.dry_run_stats,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
