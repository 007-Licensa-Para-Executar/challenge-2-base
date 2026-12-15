"""Avaliação comparativa theme-v2 (v1 vs none vs balanced).

Política obrigatória:
- Seleção entre `none` e `balanced` ocorre SOMENTE na validação preparada.
- O holdout independente é relatório congelado e NÃO entra na escolha do vencedor.
- Não sobrescreve artefatos em `dist/` (raiz da v1).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import classification_report, confusion_matrix, f1_score

from data.taxonomy import SAFEGUARD_CLASS
from models.predictor import ClinicalThemePredictor
from models.torch_mlp import THEME_CLASSES, compute_ece

ROOT = Path(__file__).resolve().parent.parent
PREPARED = ROOT / "data" / "prepared" / "theme_v2"
HOLDOUT_DEFAULT = ROOT / "evaluation" / "theme_holdout_v2.json"
SHORT_MAX = 150
THEME_TO_IDX = {t: i for i, t in enumerate(THEME_CLASSES)}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _load_rows(path: Path) -> list[dict[str, Any]]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"Esperado lista JSON em {path}")
    for row in rows:
        if "texto" not in row or "macro_tema" not in row:
            raise ValueError(f"Linha inválida em {path}: {row.get('id')}")
        row.setdefault("length_bin", "short" if len(row["texto"]) < SHORT_MAX else "long")
        row.setdefault("char_count", len(row["texto"]))
    return rows


def _predict_rows(
    predictor: ClinicalThemePredictor,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    texts = [r["texto"] for r in rows]
    y_true = np.asarray([THEME_TO_IDX[r["macro_tema"]] for r in rows])
    dists = predictor.predict_batch(texts)
    probs = np.asarray(
        [[d.probabilities[t] for t in THEME_CLASSES] for d in dists],
        dtype=np.float64,
    )
    y_argmax = probs.argmax(axis=1)
    y_policy = np.asarray(
        [
            THEME_TO_IDX[SAFEGUARD_CLASS]
            if d.is_fallback
            else THEME_TO_IDX[d.primary_theme]
            for d in dists
        ]
    )
    conf = probs.max(axis=1)
    abstained = np.asarray([d.is_fallback for d in dists], dtype=bool)

    def pack(y_pred: np.ndarray, name: str) -> dict[str, Any]:
        report = classification_report(
            y_true,
            y_pred,
            labels=list(range(len(THEME_CLASSES))),
            target_names=THEME_CLASSES,
            output_dict=True,
            zero_division=0,
        )
        cm = confusion_matrix(
            y_true, y_pred, labels=list(range(len(THEME_CLASSES)))
        ).tolist()
        wrong = y_pred != y_true
        false_outros = (y_pred == THEME_TO_IDX[SAFEGUARD_CLASS]) & (
            y_true != THEME_TO_IDX[SAFEGUARD_CLASS]
        )
        high_conf_errors = wrong & (conf >= 0.95)
        return {
            "policy": name,
            "n": int(len(rows)),
            "accuracy": float(np.mean(y_pred == y_true)),
            "macro_f1": float(
                f1_score(
                    y_true,
                    y_pred,
                    labels=list(range(len(THEME_CLASSES))),
                    average="macro",
                    zero_division=0,
                )
            ),
            "classification_report": report,
            "confusion_matrix": cm,
            "confusion_matrix_labels": list(THEME_CLASSES),
            "false_outros_rate": float(false_outros.mean()) if len(rows) else 0.0,
            "false_outros_count": int(false_outros.sum()),
            "overconfidence_error_rate_ge_0_95": float(high_conf_errors.mean())
            if len(rows)
            else 0.0,
            "mean_confidence_correct": float(conf[~wrong].mean())
            if (~wrong).any()
            else None,
            "mean_confidence_error": float(conf[wrong].mean()) if wrong.any() else None,
        }

    argmax_metrics = pack(y_argmax, "argmax")
    policy_metrics = pack(y_policy, "threshold_margin")
    policy_metrics["abstention_rate"] = float(abstained.mean()) if len(rows) else 0.0
    policy_metrics["abstention_count"] = int(abstained.sum())
    policy_metrics["determined_coverage"] = float((~abstained).mean()) if len(rows) else 0.0

    # Fatias por comprimento e curtos clínicos.
    slices: dict[str, Any] = {}
    for bin_name in ("short", "long"):
        idx = [i for i, r in enumerate(rows) if r.get("length_bin") == bin_name]
        if not idx:
            continue
        sub_true = y_true[idx]
        sub_pred = y_policy[idx]
        sub_conf = conf[idx]
        clinical = np.asarray(
            [rows[i]["macro_tema"] != SAFEGUARD_CLASS for i in idx], dtype=bool
        )
        false_outros = (sub_pred == THEME_TO_IDX[SAFEGUARD_CLASS]) & (
            sub_true != THEME_TO_IDX[SAFEGUARD_CLASS]
        )
        slices[bin_name] = {
            "n": len(idx),
            "accuracy": float(np.mean(sub_pred == sub_true)),
            "macro_f1": float(
                f1_score(
                    sub_true,
                    sub_pred,
                    labels=list(range(len(THEME_CLASSES))),
                    average="macro",
                    zero_division=0,
                )
            ),
            "false_outros_rate": float(false_outros.mean()),
            "clinical_n": int(clinical.sum()),
            "clinical_false_outros_rate": float(false_outros[clinical].mean())
            if clinical.any()
            else None,
            "mean_confidence": float(sub_conf.mean()),
        }

    ece = float(compute_ece(probs, y_true))
    return {
        "argmax": argmax_metrics,
        "threshold_policy": policy_metrics,
        "ece": ece,
        "length_slices": slices,
        "label_counts": dict(Counter(r["macro_tema"] for r in rows)),
    }


def _load_predictor(model_dir: Path) -> ClinicalThemePredictor:
    model_path = model_dir / "best_theme_mlp.pt"
    embedder_path = model_dir / "theme_embedder.joblib"
    if not model_path.exists() or not embedder_path.exists():
        raise FileNotFoundError(
            f"Artefatos ausentes em {model_dir}. Treine antes com --dist-dir {model_dir}."
        )
    return ClinicalThemePredictor(model_path=model_path, vectorizer_path=embedder_path)


def select_winner(val_results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Escolhe none vs balanced pela macro-F1 da política operacional na validação."""
    ranked = sorted(
        (
            (
                name,
                data["threshold_policy"]["macro_f1"],
                data["threshold_policy"]["accuracy"],
            )
            for name, data in val_results.items()
            if name.startswith("v2")
        ),
        key=lambda item: (item[1], item[2]),
        reverse=True,
    )
    if not ranked:
        return {"winner": None, "reason": "no_v2_models"}
    winner, f1, acc = ranked[0]
    return {
        "winner": winner,
        "metric": "validation_threshold_macro_f1",
        "validation_macro_f1": f1,
        "validation_accuracy": acc,
        "ranking": [
            {"model": n, "validation_macro_f1": f, "validation_accuracy": a}
            for n, f, a in ranked
        ],
        "note": "Holdout não participa desta escolha.",
    }


def evaluate(
    models: dict[str, Path],
    *,
    validation_path: Path,
    test_path: Path | None,
    holdout_path: Path,
    out_path: Path,
    select_on: str = "validation",
) -> dict[str, Any]:
    if select_on != "validation":
        raise ValueError("selection_policy exige select_on=validation")

    validation_rows = _load_rows(validation_path)
    holdout_rows = _load_rows(holdout_path)
    test_rows = _load_rows(test_path) if test_path and test_path.exists() else None

    # Proteção: holdout não pode overlapped com validação/teste preparados.
    prepared_texts = {_normalize(r["texto"]) for r in validation_rows}
    if test_rows:
        prepared_texts |= {_normalize(r["texto"]) for r in test_rows}
    overlap = [r["id"] for r in holdout_rows if _normalize(r["texto"]) in prepared_texts]
    if overlap:
        raise ValueError(f"Holdout overlap com split preparado: {overlap[:10]}")

    report: dict[str, Any] = {
        "selection_policy": (
            "Escolher vencedor none/balanced SOMENTE pela validação. "
            "Holdout é relatório congelado e não-seleção."
        ),
        "short_max_chars": SHORT_MAX,
        "models": {},
        "validation": {},
        "test": {},
        "holdout_report_only": {},
    }

    val_for_selection: dict[str, dict[str, Any]] = {}
    for name, model_dir in models.items():
        predictor = _load_predictor(model_dir)
        val_metrics = _predict_rows(predictor, validation_rows)
        report["validation"][name] = val_metrics
        if name.startswith("v2"):
            val_for_selection[name] = val_metrics
        if test_rows is not None:
            report["test"][name] = _predict_rows(predictor, test_rows)
        report["holdout_report_only"][name] = _predict_rows(predictor, holdout_rows)
        report["models"][name] = str(model_dir)

    report["winner_by_validation"] = select_winner(val_for_selection)
    report["holdout_disclaimer"] = (
        "Métricas em holdout_report_only são informativas/congeladas. "
        "Não usar para early stopping, threshold tuning ou escolha none vs balanced."
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.resolve() == (ROOT / "dist").resolve():
        raise ValueError("Recusado escrever na raiz dist/ da v1")
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Avaliação theme-v2 (seleção só na validação)")
    parser.add_argument(
        "--models",
        default="v1=dist,v2_none=dist/theme-v2/none,v2_balanced=dist/theme-v2/balanced",
        help="Lista name=dir separada por vírgulas",
    )
    parser.add_argument(
        "--validation",
        default=str(PREPARED / "validation.json"),
    )
    parser.add_argument("--test", default=str(PREPARED / "test.json"))
    parser.add_argument("--holdout", default=str(HOLDOUT_DEFAULT))
    parser.add_argument(
        "--out",
        default=str(ROOT / "dist" / "theme-v2" / "comparison_v1_v2.json"),
    )
    parser.add_argument("--select-on", default="validation", choices=["validation"])
    parser.add_argument(
        "--holdout-report-only",
        action="store_true",
        help="Flag documental; holdout já é somente relatório.",
    )
    args = parser.parse_args()

    models: dict[str, Path] = {}
    for part in args.models.split(","):
        name, _, raw = part.partition("=")
        if not name or not raw:
            raise ValueError(f"Entrada de modelo inválida: {part!r}")
        models[name.strip()] = (ROOT / raw.strip()).resolve()

    report = evaluate(
        models,
        validation_path=Path(args.validation),
        test_path=Path(args.test) if args.test else None,
        holdout_path=Path(args.holdout),
        out_path=Path(args.out),
        select_on=args.select_on,
    )
    winner = report.get("winner_by_validation", {})
    print(
        json.dumps(
            {
                "out": args.out,
                "winner_by_validation": winner,
                "holdout_is_report_only": True,
                "models_evaluated": list(report.get("models", {})),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
