"""Preparação reproduzível Emotion-v2 (sem treinar).

- Gate de licença via emotion_v2_sources.
- Ingestão opcional da fonte autorizada (Equilibrium, Apache-2.0).
- Fallback/fixture sintético fictício para testes e preparação offline.
- Splits reproduzíveis, manifesto com hashes, holdout excluído do treino.
- Não escreve em dist/ nem sobrescreve theme-v2 / polaridade / risco.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from data.emotion_v2_audit import audit_ekman_mapping
from data.emotion_v2_sources import (
    DEFAULT_AUTHORIZED_SOURCE,
    assert_download_allowed,
    provenance_report,
)
from data.fetch_goemotions import (
    CLINICAL_PRIORITY,
    EKMAN_LABELS,
    load_raw_batches,
    preprocess_goemotions,
)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PREPARED_DIR = ROOT / "data" / "prepared" / "emotion_v2"
HOLDOUT_PATH = ROOT / "evaluation" / "emotion_holdout_v2.json"
RAW_EQUILIBRIUM = ROOT / "data" / "raw" / "emotional-dataset-pt-br"
REPO_URL = "https://github.com/Equilibrium-Residencia-IA/emotional-dataset-pt-br.git"
SHORT_MAX_CHARS = 120
DEFAULT_SEED = 42


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _text_hash(text: str) -> str:
    return hashlib.sha256(_norm_text(text).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def assign_primary(row: dict[str, Any] | pd.Series) -> str:
    for label in CLINICAL_PRIORITY:
        if int(row.get(label, 0) or 0) == 1:
            return label
    return "neutro"


def validate_multihot_row(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    text = str(row.get("text") or "").strip()
    if not text:
        errors.append("empty_text")
    for label in EKMAN_LABELS:
        val = row.get(label)
        if val not in (0, 1, 0.0, 1.0, True, False):
            errors.append(f"invalid_label:{label}")
        else:
            row[label] = int(val)
    if sum(int(row.get(l, 0)) for l in EKMAN_LABELS) == 0:
        errors.append("no_emotion_flags")
    return errors


def drop_invalid_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for row in rows:
        errs = validate_multihot_row(row)
        if errs:
            rejected.append({"id": row.get("id"), "errors": errs})
        else:
            kept.append(row)
    return kept, {"rejected_n": len(rejected), "rejected_sample": rejected[:20]}


def deduplicate_multilabel(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Une duplicatas de texto; união de rótulos; conflito se primárias diferem antes da união."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        buckets.setdefault(_text_hash(row["text"]), []).append(row)

    kept: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for th, group in buckets.items():
        primaries = {assign_primary(r) for r in group}
        merged = dict(group[0])
        for label in EKMAN_LABELS:
            merged[label] = int(any(int(r.get(label, 0)) for r in group))
        # Neutralidade exclusão: se há emoção explícita, zera neutro
        if any(merged[l] for l in EKMAN_LABELS if l != "neutro"):
            merged["neutro"] = 0
        merged["primary_emotion"] = assign_primary(merged)
        merged["text_hash"] = th
        merged["char_count"] = len(merged["text"])
        merged["length_bin"] = "short" if merged["char_count"] < SHORT_MAX_CHARS else "long"
        if len(group) > 1 and len(primaries) > 1:
            conflicts.append(
                {
                    "text_hash": th,
                    "ids": [r.get("id") for r in group],
                    "primaries_before_merge": sorted(primaries),
                    "primary_after_merge": merged["primary_emotion"],
                }
            )
        kept.append(merged)
    return kept, {
        "input_n": len(rows),
        "kept_n": len(kept),
        "duplicate_groups": sum(1 for g in buckets.values() if len(g) > 1),
        "label_conflicts_n": len(conflicts),
        "label_conflicts_sample": conflicts[:20],
    }


def assert_holdout_disjoint(train_rows: list[dict[str, Any]], holdout_path: Path = HOLDOUT_PATH) -> None:
    holdout = json.loads(holdout_path.read_text(encoding="utf-8"))
    hold_hashes = {_text_hash(item["text"]) for item in holdout}
    leak = [r["id"] for r in train_rows if r.get("text_hash") in hold_hashes]
    if leak:
        raise ValueError(f"Holdout vazou para o corpus de treino: {leak[:10]}")


def length_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lengths = [int(r["char_count"]) for r in rows]
    if not lengths:
        return {"n": 0}
    lengths_sorted = sorted(lengths)
    mid = len(lengths_sorted) // 2
    return {
        "n": len(lengths),
        "min": lengths_sorted[0],
        "max": lengths_sorted[-1],
        "mean": round(sum(lengths) / len(lengths), 2),
        "median": lengths_sorted[mid],
        "short_n": sum(1 for r in rows if r["length_bin"] == "short"),
        "long_n": sum(1 for r in rows if r["length_bin"] == "long"),
        "short_max_chars": SHORT_MAX_CHARS,
    }


def label_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    multi = {l: int(sum(int(r.get(l, 0)) for r in rows)) for l in EKMAN_LABELS}
    primary = dict(Counter(r["primary_emotion"] for r in rows))
    multi_rate = sum(1 for r in rows if sum(int(r.get(l, 0)) for l in EKMAN_LABELS) > 1)
    return {
        "multilabel_positive_counts": multi,
        "primary_counts": primary,
        "rows_with_multiple_ekman": multi_rate,
        "multi_label_row_rate": round(multi_rate / max(len(rows), 1), 4),
    }


def stratified_split_by_primary(
    rows: list[dict[str, Any]],
    seed: int = DEFAULT_SEED,
    train_ratio: float = 0.8,
    val_ratio: float = 0.1,
) -> dict[str, list[dict[str, Any]]]:
    """Split estratificado por primary_emotion; group_id impede vazamento de grupo."""
    import random

    rng = random.Random(seed)
    by_label: dict[str, list[dict[str, Any]]] = {l: [] for l in EKMAN_LABELS}
    for row in rows:
        by_label.setdefault(row["primary_emotion"], []).append(row)

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "validation": [], "test": []}
    for label, items in by_label.items():
        # Agrupa por group_id
        groups: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            gid = str(item.get("group_id") or item["id"])
            groups.setdefault(gid, []).append(item)
        gids = list(groups.keys())
        rng.shuffle(gids)
        n = len(gids)
        n_train = int(n * train_ratio)
        n_val = int(n * val_ratio)
        train_g, val_g, test_g = gids[:n_train], gids[n_train : n_train + n_val], gids[n_train + n_val :]
        for g in train_g:
            for row in groups[g]:
                row = dict(row)
                row["split"] = "train"
                splits["train"].append(row)
        for g in val_g:
            for row in groups[g]:
                row = dict(row)
                row["split"] = "validation"
                splits["validation"].append(row)
        for g in test_g:
            for row in groups[g]:
                row = dict(row)
                row["split"] = "test"
                splits["test"].append(row)
        _ = label
    return splits


def build_synthetic_corpus(seed: int = DEFAULT_SEED) -> list[dict[str, Any]]:
    """Corpus fictício multilabel (diário) para preparação offline / testes."""
    import random

    rng = random.Random(seed)
    # Textos distintos do holdout (evaluation/emotion_holdout_v2.json).
    templates: list[tuple[str, dict[str, int], str]] = [
        ("A aprovação do edital me deixou eufórico o resto da manhã.", {"alegria": 1}, "alegria"),
        ("Agradeço o suporte da turma e me sinto esperançoso de novo.", {"alegria": 1}, "alegria"),
        ("Luto ainda recente: a casa parece menor sem a presença dela.", {"tristeza": 1}, "tristeza"),
        ("O choro veio sem motivo aparente e durou uma hora.", {"tristeza": 1}, "tristeza"),
        ("Tenho medo constante de perder a bolsa no próximo semestre.", {"medo": 1}, "medo"),
        ("A tensão antes da banca me deixou com as mãos frias.", {"medo": 1}, "medo"),
        ("A revolta com a cobrança abusiva me fez responder seco.", {"raiva": 1}, "raiva"),
        ("Fiquei irritado com a fila e com o tom grosseiro do atendente.", {"raiva": 1}, "raiva"),
        ("O lixo acumulado na pia me causou aversão imediata.", {"nojo": 1}, "nojo"),
        ("A textura da comida passada me fez recuar enjoado.", {"nojo": 1}, "nojo"),
        ("De repente o telefone tocou com um código que eu não reconheci.", {"surpresa": 1}, "surpresa"),
        ("Não esperava o e-mail da diretoria naquela hora.", {"surpresa": 1}, "surpresa"),
        ("Separei os documentos por pasta e atualizei o índice.", {"neutro": 1}, "neutro"),
        ("Varri a varanda, troquei a lâmpada e fechei as janelas.", {"neutro": 1}, "neutro"),
        ("Relato só o sintoma: formigamento no braço após o treino.", {"neutro": 1}, "fisico_sem_afeto"),
        ("A meta trimestral e o atraso do fornecedor me deixaram apreensivo.", {"medo": 1}, "medo"),
        ("Sorri com o feedback, embora a insegurança da entrega continue.", {"alegria": 1, "medo": 1}, "multi"),
        ("O susto da pegadinha virou irritação quando perceberam o exagero.", {"surpresa": 1, "raiva": 1}, "multi"),
        ("Não sei rotular o clima de hoje; só registrei os fatos.", {"neutro": 1}, "ambiguo"),
        ("A carta inesperada me animou e ao mesmo tempo me deixou confuso.", {"alegria": 1, "surpresa": 1}, "multi"),
    ]
    rows: list[dict[str, Any]] = []
    idx = 0
    for base_text, flags, family in templates:
        for variant in range(8):
            idx += 1
            suffix = "" if variant == 0 else f" Registro sintético {variant}."
            text = base_text + suffix
            row = {
                "id": f"syn_em_v2_{idx:04d}",
                "text": text,
                # Um grupo por variante evita colapsar o split estratificado.
                "group_id": f"syn_fam_{family}_{variant}",
                "source_kind": "synthetic_emotion_v2",
                "reference_status": "synthetic fictional multilabel; not clinical",
            }
            for label in EKMAN_LABELS:
                row[label] = int(flags.get(label, 0))
            if sum(row[l] for l in EKMAN_LABELS if l != "neutro") > 0:
                row["neutro"] = 0
            row["primary_emotion"] = assign_primary(row)
            row["text_hash"] = _text_hash(text)
            row["char_count"] = len(text)
            row["length_bin"] = "short" if len(text) < SHORT_MAX_CHARS else "long"
            rows.append(row)
    rng.shuffle(rows)
    return rows


def rows_from_goemotions_df(df: pd.DataFrame, source_kind: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _, rec in df.iterrows():
        row = {
            "id": str(rec.get("id")),
            "text": str(rec["text"]),
            "group_id": str(rec.get("id")),
            "source_kind": source_kind,
            "reference_status": "goemotions_pt_mapped_ekman; experimental",
            "split_original": str(rec.get("split_original", "")),
        }
        for label in EKMAN_LABELS:
            row[label] = int(rec[label])
        row["primary_emotion"] = str(rec.get("primary_emotion") or assign_primary(row))
        row["text_hash"] = _text_hash(row["text"])
        row["char_count"] = len(row["text"])
        row["length_bin"] = "short" if row["char_count"] < SHORT_MAX_CHARS else "long"
        rows.append(row)
    return rows


def ingest_equilibrium(allow_download: bool, source_dir: Path | None = None) -> list[dict[str, Any]]:
    assert_download_allowed("equilibrium_ptbr")
    path = source_dir
    if path is None:
        path = RAW_EQUILIBRIUM
        if not path.exists():
            if not allow_download:
                raise FileNotFoundError(
                    f"Fonte Equilibrium ausente em {path}. Use --allow-download ou --mode synthetic."
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            logger.info("Clonando fonte autorizada (Apache-2.0): %s", REPO_URL)
            subprocess.run(
                ["git", "clone", "--depth", "1", REPO_URL, str(path)],
                check=True,
            )
    raw = load_raw_batches(path)
    clean = preprocess_goemotions(raw, min_words=2)
    return rows_from_goemotions_df(clean, source_kind="equilibrium_ptbr")


def comparison_plan() -> dict[str, Any]:
    return {
        "shared_splits": True,
        "selection_split": "validation",
        "report_only": ["test", "emotion_holdout_v2"],
        "candidates": [
            {
                "id": "A_mlp_tfidf",
                "description": "MLP NumPy + TF-IDF atual (train_emotion.py)",
                "artifact_dir": "dist/emotion-v2/baseline_tfidf/",
            },
            {
                "id": "B_mlp_sbert_e5",
                "description": "MLP + SBERT multilingual-e5-small (candidato)",
                "artifact_dir": "dist/emotion-v2/candidate_sbert/",
            },
            {
                "id": "C_linear_embeddings",
                "description": "Baseline linear em embeddings (opcional)",
                "artifact_dir": "dist/emotion-v2/candidate_linear/",
            },
        ],
        "metrics": [
            "macro_f1_multilabel",
            "micro_f1_multilabel",
            "per_class_precision_recall_f1",
            "primary_confusion_matrix",
            "neutral_accuracy",
            "explicit_emotion_false_negative_rate",
            "confidence_on_errors",
            "abstention_rate",
            "short_vs_long_macro_f1",
        ],
        "status": "structure_only_no_training",
    }


def export_split_csvs(splits: dict[str, list[dict[str, Any]]], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cols = ["id", "text", *EKMAN_LABELS, "primary_emotion", "group_id", "source_kind", "char_count", "length_bin"]
    hashes: dict[str, str] = {}
    for name, rows in splits.items():
        path = out_dir / f"{name}.csv"
        frame = pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
        frame.to_csv(path, index=False, encoding="utf-8")
        hashes[name] = _file_sha256(path)
    return hashes


def prepare_emotion_v2(
    mode: str = "synthetic",
    seed: int = DEFAULT_SEED,
    allow_download: bool = False,
    output_dir: Path = PREPARED_DIR,
    holdout_path: Path = HOLDOUT_PATH,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    if mode not in {"synthetic", "equilibrium"}:
        raise ValueError("mode deve ser 'synthetic' ou 'equilibrium'")

    provenance = provenance_report()
    mapping = audit_ekman_mapping()

    if mode == "equilibrium":
        rows = ingest_equilibrium(allow_download=allow_download, source_dir=source_dir)
        chosen = DEFAULT_AUTHORIZED_SOURCE
    else:
        rows = build_synthetic_corpus(seed=seed)
        chosen = "synthetic_fixture"

    rows, invalid_report = drop_invalid_rows(rows)
    rows, dedup_report = deduplicate_multilabel(rows)

    if holdout_path.exists():
        hold_hashes = {
            _text_hash(item["text"])
            for item in json.loads(holdout_path.read_text(encoding="utf-8"))
        }
        before = len(rows)
        rows = [r for r in rows if r.get("text_hash") not in hold_hashes]
        dedup_report["holdout_filtered_n"] = before - len(rows)

    # Preserva splits originais do GoEmotions quando disponíveis
    if mode == "equilibrium" and any(r.get("split_original") in {"train", "dev", "test"} for r in rows):
        splits = {"train": [], "validation": [], "test": []}
        for row in rows:
            key = {"train": "train", "dev": "validation", "test": "test"}.get(
                str(row.get("split_original")), "train"
            )
            row = dict(row)
            row["split"] = key
            splits[key].append(row)
    else:
        splits = stratified_split_by_primary(rows, seed=seed)

    all_for_holdout_check = splits["train"] + splits["validation"] + splits["test"]
    if holdout_path.exists():
        assert_holdout_disjoint(all_for_holdout_check, holdout_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_hashes = export_split_csvs(splits, output_dir)

    stats = {
        "mode": mode,
        "chosen_source": chosen,
        "seed": seed,
        "total_n": len(all_for_holdout_check),
        "splits": {k: len(v) for k, v in splits.items()},
        "label_stats_all": label_stats(all_for_holdout_check),
        "label_stats_by_split": {k: label_stats(v) for k, v in splits.items()},
        "length_stats_all": length_stats(all_for_holdout_check),
        "length_stats_by_split": {k: length_stats(v) for k, v in splits.items()},
        "invalid_report": invalid_report,
        "dedup_report": dedup_report,
        "csv_sha256": csv_hashes,
        "holdout_path": str(holdout_path.relative_to(ROOT)) if holdout_path.exists() else None,
        "holdout_excluded_from_training": True,
    }

    manifest = {
        "seed": seed,
        "mode": mode,
        "source": chosen,
        "license": provenance["sources"].get(
            chosen if chosen in provenance["sources"] else DEFAULT_AUTHORIZED_SOURCE,
            {},
        ),
        "ekman_labels": list(EKMAN_LABELS),
        "short_max_chars": SHORT_MAX_CHARS,
        "artifacts": {
            "train": "train.csv",
            "validation": "validation.csv",
            "test": "test.csv",
            "csv_sha256": csv_hashes,
        },
        "stats_summary": {
            "total_n": stats["total_n"],
            "splits": stats["splits"],
            "primary_counts": stats["label_stats_all"]["primary_counts"],
        },
        "training_forbidden_in_this_phase": True,
    }

    _write_json(output_dir / "provenance_report.json", provenance)
    _write_json(output_dir / "mapping_audit.json", mapping)
    _write_json(output_dir / "label_stats.json", stats["label_stats_all"])
    _write_json(output_dir / "length_stats.json", stats["length_stats_all"])
    _write_json(output_dir / "split_manifest.json", manifest)
    _write_json(output_dir / "prep_report.json", stats)
    _write_json(output_dir / "comparison_plan.json", comparison_plan())

    # Também espelha CSVs no layout esperado por train_emotion (sem treinar agora)
    goemotions_mirror = output_dir / "goemotions_splits"
    goemotions_mirror.mkdir(parents=True, exist_ok=True)
    for name in ("train", "validation", "test"):
        src = output_dir / f"{name}.csv"
        dst = goemotions_mirror / f"{name}.csv"
        dst.write_bytes(src.read_bytes())

    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Prepara Emotion-v2 (sem treinar).")
    parser.add_argument("--mode", choices=["synthetic", "equilibrium"], default="synthetic")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="Permite clonar Equilibrium somente se a licença estiver autorizada.",
    )
    parser.add_argument("--source-dir", type=str, default=None)
    parser.add_argument("--output-dir", type=str, default=str(PREPARED_DIR))
    args = parser.parse_args()

    stats = prepare_emotion_v2(
        mode=args.mode,
        seed=args.seed,
        allow_download=args.allow_download,
        output_dir=Path(args.output_dir),
        source_dir=Path(args.source_dir) if args.source_dir else None,
    )
    print(json.dumps({"ok": True, "total_n": stats["total_n"], "splits": stats["splits"]}, indent=2))


if __name__ == "__main__":
    main()
