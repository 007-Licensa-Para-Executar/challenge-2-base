"""Comparação planejada A/B/C Emotion-v2 (validação para ranking; teste report-only).

A = baseline TF-IDF + MLP NumPy
B = candidato SBERT + cabeça multirrótulo vencedora
C = cabeça linear em embeddings (se head_linear existir)
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from evaluation.emotion_v2_selection import SELECTION_WEIGHTS, selection_score
from models.emotion_net import EKMAN_LABELS, EmotionPipeline
from models.emotion_sbert import EmotionSbertPipeline
from models.train_emotion_sbert import evaluate_pipeline

logger = logging.getLogger(__name__)

DEFAULT_DATA = Path("data/prepared/emotion_v2/goemotions_splits")
BASELINE = Path("dist/emotion-v2/baseline_tfidf")
CANDIDATE = Path("dist/emotion-v2/candidate_sbert")


def _eval_tfidf(model_path: Path, df: pd.DataFrame) -> dict[str, Any]:
    pipe = EmotionPipeline.load(model_path)
    texts = df["text"].fillna("").tolist()
    Y = df[EKMAN_LABELS].to_numpy()
    from sklearn.metrics import f1_score, precision_score, recall_score

    P = pipe.predict_proba(texts)
    Yhat = (P >= pipe.thresholds_).astype(int)
    prim_true = df["primary_emotion"].tolist()
    prim_pred = [pipe.predict_primary_emotion(t)["primary_emotion"] for t in texts]
    multi = {
        "f1_macro": round(float(f1_score(Y, Yhat, average="macro", zero_division=0)), 4),
        "f1_micro": round(float(f1_score(Y, Yhat, average="micro", zero_division=0)), 4),
        "per_class": {
            lab: {
                "precision": round(float(precision_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
                "recall": round(float(recall_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
                "f1": round(float(f1_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
            }
            for j, lab in enumerate(EKMAN_LABELS)
        },
    }
    primary_f1 = round(
        float(f1_score(prim_true, prim_pred, labels=list(EKMAN_LABELS), average="macro", zero_division=0)),
        4,
    )
    return {
        "family": "tfidf_mlp",
        "multilabel": multi,
        "primary_f1_macro": primary_f1,
        "note": "Sem abstenção real (EmotionPipeline sempre devolve primária).",
    }


def compare(
    data_dir: Path,
    baseline_dir: Path,
    candidate_dir: Path,
    split: str = "validation",
) -> dict[str, Any]:
    if split not in {"validation", "test"}:
        raise ValueError("split deve ser validation ou test")
    df = pd.read_csv(data_dir / f"{split}.csv")
    results: dict[str, Any] = {"split": split, "n": len(df), "models": {}}

    baseline_model = baseline_dir / "emotion_classifier.joblib"
    if baseline_model.exists():
        results["models"]["A_baseline_tfidf"] = _eval_tfidf(baseline_model, df)
    else:
        results["models"]["A_baseline_tfidf"] = {"error": "missing_artifact"}

    winner_meta = candidate_dir / "pipeline_meta.joblib"
    if winner_meta.exists():
        pipe = EmotionSbertPipeline.load(candidate_dir)
        results["models"]["B_sbert_winner"] = evaluate_pipeline(pipe, df)
    else:
        results["models"]["B_sbert_winner"] = {"error": "missing_candidate"}

    linear_dir = candidate_dir / "head_linear"
    if (linear_dir / "pipeline_meta.joblib").exists():
        pipe_l = EmotionSbertPipeline.load(linear_dir)
        results["models"]["C_sbert_linear"] = evaluate_pipeline(pipe_l, df)
    else:
        results["models"]["C_sbert_linear"] = {"error": "missing_linear_head"}

    if split == "validation":
        ranking = []
        for key, rep in results["models"].items():
            if "error" in rep:
                continue
            if key.startswith("A_"):
                bundle = {
                    "multilabel_f1_macro": float(rep["multilabel"]["f1_macro"]),
                    "primary_f1_macro": float(rep["primary_f1_macro"]),
                    "recall_medo_primary": float(rep["multilabel"]["per_class"]["medo"]["recall"]),
                    "recall_nojo_primary": float(rep["multilabel"]["per_class"]["nojo"]["recall"]),
                    "neutro_primary_accuracy": 0.0,
                    "primary_f1_macro_long": 0.0,
                }
            else:
                bundle = {
                    "multilabel_f1_macro": float(rep["multilabel"]["f1_macro"]),
                    "primary_f1_macro": float(rep["primary"]["primary_f1_macro"]),
                    "recall_medo_primary": float(rep["primary"]["recall_medo_primary"]),
                    "recall_nojo_primary": float(rep["primary"]["recall_nojo_primary"]),
                    "neutro_primary_accuracy": float(rep["primary"]["neutro_primary_accuracy"]),
                    "primary_f1_macro_long": float(rep["primary"].get("primary_f1_macro_long") or 0.0),
                }
            ranking.append({"model": key, "selection_score": selection_score(bundle), "bundle": bundle})
        ranking.sort(key=lambda x: x["selection_score"], reverse=True)
        results["validation_ranking"] = ranking
        results["selection_weights"] = SELECTION_WEIGHTS
        results["note"] = "Ranking apenas na validação; teste é report-only."
    else:
        results["note"] = "Split de teste: não usar para escolher vencedor."

    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--baseline-dir", type=Path, default=BASELINE)
    parser.add_argument("--candidate-dir", type=Path, default=CANDIDATE)
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    report = compare(args.data_dir, args.baseline_dir, args.candidate_dir, args.split)
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
