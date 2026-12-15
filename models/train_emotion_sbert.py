"""Treino do candidato Emotion-v2 SBERT (multirrótulo) — artefatos isolados.

Não sobrescreve baseline TF-IDF nem theme-v2. Seleção só na validação.
Holdout de 72 exemplos é ignorado de propósito.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

from evaluation.emotion_v2_selection import (
    HEAD_KINDS,
    PRIMARY_POLICIES,
    SELECTION_WEIGHTS,
    passes_hard_constraints,
    selection_score,
)
from models.emotion_net import EKMAN_LABELS, EmotionPipeline
from models.emotion_sbert import (
    ARTIFACT_MANIFEST,
    EmotionSbertPipeline,
    HeadKind,
    PrimaryPolicy,
)
from models.sbert_embedder import DEFAULT_MODEL, SBERTEmbedder

logger = logging.getLogger(__name__)

DEFAULT_DATA = Path("data/prepared/emotion_v2/goemotions_splits")
DEFAULT_OUT = Path("dist/emotion-v2/candidate_sbert")
BASELINE_DIR = Path("dist/emotion-v2/baseline_tfidf")
HOLDOUT_PATH = Path("evaluation/emotion_holdout_v2.json")


def _load_split(data_dir: Path, name: str) -> pd.DataFrame:
    df = pd.read_csv(data_dir / f"{name}.csv")
    missing = [c for c in ["text", "primary_emotion", *EKMAN_LABELS] if c not in df.columns]
    if missing:
        raise ValueError(f"{name}.csv sem colunas: {missing}")
    return df


def _cache_embeddings(
    embedder: SBERTEmbedder,
    texts: list[str],
    cache_path: Path,
    force: bool = False,
) -> np.ndarray:
    if cache_path.exists() and not force:
        arr = np.load(cache_path)
        if arr.shape == (len(texts), 384):
            logger.info("Embeddings em cache: %s %s", cache_path, arr.shape)
            return arr
        logger.warning("Cache incompatível em %s; regenerando.", cache_path)
    logger.info("Calculando embeddings (%d textos) → %s", len(texts), cache_path)
    arr = embedder.transform(texts, normalize=True)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache_path, arr)
    return arr


def _primary_metrics(
    y_true: list[str],
    decisions: list[dict[str, Any]],
    texts: list[str] | None = None,
) -> dict[str, Any]:
    """Métricas de emoção principal; abstenções contam como erro na F1/acc."""
    y_pred: list[str] = []
    abstained = 0
    conf_err: list[float] = []
    for yt, d in zip(y_true, decisions):
        if d.get("abstained"):
            abstained += 1
            y_pred.append("__abstain__")
            continue
        yp = d.get("primary_emotion") or "__abstain__"
        y_pred.append(yp)
        if yp != yt:
            conf_err.append(float(d.get("confidence") or 0.0))

    # Mapa abstenção → classe fantasma fora de EKMAN para accuracy estrita.
    labels_eval = list(EKMAN_LABELS)
    y_pred_mapped = [p if p in labels_eval else labels_eval[-1] for p in y_pred]
    # Accuracy: abstenção = erro
    acc = float(np.mean([a == b and not d.get("abstained") for a, b, d in zip(y_true, y_pred_mapped, decisions)]))
    f1_macro = float(
        f1_score(y_true, y_pred_mapped, labels=labels_eval, average="macro", zero_division=0)
    )
    report = classification_report(
        y_true, y_pred_mapped, labels=labels_eval, output_dict=True, zero_division=0
    )
    per_recall = {lab: float(report[lab]["recall"]) for lab in labels_eval}
    neut_mask = [yt == "neutro" for yt in y_true]
    neut_acc = (
        float(
            np.mean(
                [
                    (not d.get("abstained")) and d.get("primary_emotion") == "neutro"
                    for yt, d, m in zip(y_true, decisions, neut_mask)
                    if m
                ]
            )
        )
        if any(neut_mask)
        else 0.0
    )
    # Falsas emoções em neutro: predizer algo ≠ neutro (ou abster conta separado)
    false_emotion_on_neutro = 0
    neut_n = sum(neut_mask)
    for yt, d, m in zip(y_true, decisions, neut_mask):
        if not m:
            continue
        if d.get("abstained"):
            continue
        if d.get("primary_emotion") not in (None, "neutro"):
            false_emotion_on_neutro += 1

    long_f1 = None
    short_f1 = None
    if texts is not None:
        short = [len(t or "") < 120 for t in texts]
        long = [not s for s in short]

        def _f1(mask: list[bool]) -> float | None:
            if not any(mask):
                return None
            yt = [y_true[i] for i, m in enumerate(mask) if m]
            yp = [y_pred_mapped[i] for i, m in enumerate(mask) if m]
            return float(f1_score(yt, yp, labels=labels_eval, average="macro", zero_division=0))

        short_f1 = _f1(short)
        long_f1 = _f1(long)

    cm = confusion_matrix(y_true, y_pred_mapped, labels=labels_eval)
    return {
        "primary_accuracy": round(acc, 4),
        "primary_f1_macro": round(f1_macro, 4),
        "recall_medo_primary": round(per_recall["medo"], 4),
        "recall_nojo_primary": round(per_recall["nojo"], 4),
        "neutro_primary_accuracy": round(neut_acc, 4),
        "false_emotion_rate_on_neutro": round(false_emotion_on_neutro / max(neut_n, 1), 4),
        "abstention_rate": round(abstained / max(len(y_true), 1), 4),
        "mean_confidence_on_primary_errors": round(float(np.mean(conf_err)), 4) if conf_err else None,
        "primary_f1_macro_short": None if short_f1 is None else round(short_f1, 4),
        "primary_f1_macro_long": None if long_f1 is None else round(long_f1, 4),
        "confusion_matrix": {"labels": labels_eval, "matrix": cm.tolist()},
        "classification_report": report,
    }


def evaluate_pipeline(
    pipe: EmotionSbertPipeline,
    df: pd.DataFrame,
    X: np.ndarray | None = None,
) -> dict[str, Any]:
    texts = df["text"].fillna("").tolist()
    Y = df[EKMAN_LABELS].to_numpy()
    if X is None:
        P = pipe.predict_proba(texts)
    else:
        P = pipe.predict_proba_from_embeddings(X)
    Yhat = (P >= pipe.thresholds_).astype(int)
    decisions = []
    for p in P:
        d = pipe.decide_primary(p)
        decisions.append(
            {
                "primary_emotion": d.primary_emotion,
                "confidence": d.confidence,
                "abstained": d.abstained,
                "abstention_reason": d.abstention_reason,
            }
        )
    multi = {
        "f1_macro": round(float(f1_score(Y, Yhat, average="macro", zero_division=0)), 4),
        "f1_micro": round(float(f1_score(Y, Yhat, average="micro", zero_division=0)), 4),
        "per_class": {},
    }
    for j, lab in enumerate(EKMAN_LABELS):
        multi["per_class"][lab] = {
            "precision": round(float(precision_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
            "recall": round(float(recall_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
            "f1": round(float(f1_score(Y[:, j], Yhat[:, j], zero_division=0)), 4),
            "threshold": round(float(pipe.thresholds_[j]), 4),
            "support": int(Y[:, j].sum()),
        }
    primary = _primary_metrics(df["primary_emotion"].tolist(), decisions, texts)
    return {
        "n": len(df),
        "multilabel": multi,
        "primary": primary,
        "primary_policy": pipe.primary_policy,
        "head_kind": pipe.head_kind,
    }


def _selection_bundle(eval_rep: dict[str, Any]) -> dict[str, float]:
    primary = eval_rep["primary"]
    return {
        "multilabel_f1_macro": float(eval_rep["multilabel"]["f1_macro"]),
        "primary_f1_macro": float(primary["primary_f1_macro"]),
        "recall_medo_primary": float(primary["recall_medo_primary"]),
        "recall_nojo_primary": float(primary["recall_nojo_primary"]),
        "neutro_primary_accuracy": float(primary["neutro_primary_accuracy"]),
        "primary_f1_macro_long": float(primary.get("primary_f1_macro_long") or 0.0),
        "abstention_rate": float(primary["abstention_rate"]),
        "mean_confidence_on_primary_errors": float(
            primary.get("mean_confidence_on_primary_errors") or 0.0
        ),
        "primary_policy": eval_rep["primary_policy"],
    }


def assert_isolation(out_dir: Path) -> None:
    out_dir = out_dir.resolve()
    forbidden = [
        Path("dist/emotion_classifier.joblib").resolve(),
        Path("dist/emotion-v2/baseline_tfidf").resolve(),
        Path("dist/theme-v2").resolve(),
    ]
    if out_dir in forbidden or any(str(out_dir).startswith(str(f) + "/") for f in forbidden[1:]):
        raise RuntimeError(f"Saída insegura: {out_dir}")
    if "candidate_sbert" not in out_dir.parts:
        raise RuntimeError("Saída deve ficar sob dist/emotion-v2/candidate_sbert/")


def train_candidate(
    data_dir: Path,
    out_dir: Path,
    *,
    heads: list[HeadKind],
    policies: list[PrimaryPolicy],
    epochs: int,
    lr: float,
    batch_size: int,
    hidden_dim: int,
    dropout: float,
    patience: int,
    seed: int,
    sbert_batch_size: int,
    force_embeddings: bool,
    skip_test_eval: bool,
    dry_run: bool,
) -> dict[str, Any]:
    assert_isolation(out_dir)
    if HOLDOUT_PATH.exists():
        logger.info("Holdout presente em %s — NÃO será lido para treino/seleção.", HOLDOUT_PATH)

    train_df = _load_split(data_dir, "train")
    val_df = _load_split(data_dir, "validation")
    test_df = _load_split(data_dir, "test")

    if dry_run:
        train_df = train_df.head(64).copy()
        val_df = val_df.head(32).copy()
        test_df = test_df.head(32).copy()
        epochs = min(epochs, 2)
        logger.warning("DRY-RUN: subamostra train=%d val=%d test=%d epochs=%d", len(train_df), len(val_df), len(test_df), epochs)

    out_dir.mkdir(parents=True, exist_ok=True)
    emb_dir = out_dir / "embedding_cache"
    emb_dir.mkdir(exist_ok=True)

    embedder = SBERTEmbedder(
        model_name=DEFAULT_MODEL,
        batch_size=sbert_batch_size,
        normalize_default=True,
        local_files_only=True,
        device="cpu",
    )
    embedder.fit()

    texts_train = train_df["text"].fillna("").tolist()
    texts_val = val_df["text"].fillna("").tolist()
    texts_test = test_df["text"].fillna("").tolist()
    Y_train = train_df[EKMAN_LABELS].to_numpy()
    Y_val = val_df[EKMAN_LABELS].to_numpy()

    suffix = "_dry" if dry_run else ""
    X_train = _cache_embeddings(embedder, texts_train, emb_dir / f"train{suffix}.npy", force_embeddings)
    X_val = _cache_embeddings(embedder, texts_val, emb_dir / f"validation{suffix}.npy", force_embeddings)
    X_test = _cache_embeddings(embedder, texts_test, emb_dir / f"test{suffix}.npy", force_embeddings)

    torch.manual_seed(seed)
    np.random.seed(seed)

    candidates: list[dict[str, Any]] = []
    for head_kind in heads:
        head_dir = out_dir / f"head_{head_kind}"
        head_dir.mkdir(exist_ok=True)
        pipe = EmotionSbertPipeline(
            embedder=embedder,
            head_kind=head_kind,
            hidden_dim=hidden_dim,
            dropout=dropout,
            primary_policy="max_prob_active",
            random_state=seed,
            device="cpu",
        )
        pipe.fit_from_embeddings(
            X_train,
            Y_train,
            X_val,
            Y_val,
            epochs=epochs,
            lr=lr,
            batch_size=batch_size,
            patience=patience,
            use_pos_weight=True,
        )
        # Congela pesos; varre políticas só na validação.
        frozen_thresholds = pipe.thresholds_.copy()
        frozen_state = {k: v.detach().cpu().clone() for k, v in pipe.head_.state_dict().items()}  # type: ignore[union-attr]

        for policy in policies:
            pipe.primary_policy = policy
            pipe.thresholds_ = frozen_thresholds
            pipe.head_.load_state_dict(frozen_state)  # type: ignore[union-attr]
            val_rep = evaluate_pipeline(pipe, val_df, X_val)
            bundle = _selection_bundle(val_rep)
            ok, fails = passes_hard_constraints(bundle)
            score = selection_score(bundle)
            entry = {
                "head_kind": head_kind,
                "primary_policy": policy,
                "selection_score": score,
                "passes_hard_constraints": ok,
                "constraint_failures": fails,
                "val": val_rep,
                "best_epoch": pipe.best_epoch_,
                "thresholds": {lab: float(pipe.thresholds_[i]) for i, lab in enumerate(EKMAN_LABELS)},
            }
            candidates.append(entry)
            logger.info(
                "Candidato head=%s policy=%s score=%.4f ok=%s fails=%s",
                head_kind,
                policy,
                score,
                ok,
                fails,
            )

        pipe.primary_policy = "max_prob_active"
        pipe.save(head_dir)

    eligible = [c for c in candidates if c["passes_hard_constraints"]]
    # Baseline TF-IDF na validação (mesmo score; não altera pesos/critérios).
    baseline_val: dict[str, Any] | None = None
    baseline_model = BASELINE_DIR / "emotion_classifier.joblib"
    if baseline_model.exists():
        from models.compare_emotion_v2 import _eval_tfidf

        tfidf_rep = _eval_tfidf(baseline_model, val_df)
        # Métricas alinhadas ao bundle de seleção (primary_* da baseline sem abstenção).
        prim_true = val_df["primary_emotion"].tolist()
        base_pipe = EmotionPipeline.load(baseline_model)
        prim_pred = [base_pipe.predict_primary_emotion(t)["primary_emotion"] for t in texts_val]
        from sklearn.metrics import f1_score as _f1

        def _rec(lab: str) -> float:
            yt = [1 if y == lab else 0 for y in prim_true]
            yp = [1 if y == lab else 0 for y in prim_pred]
            return float(recall_score(yt, yp, zero_division=0))

        neut_idx = [i for i, y in enumerate(prim_true) if y == "neutro"]
        neut_acc = (
            float(np.mean([prim_pred[i] == "neutro" for i in neut_idx])) if neut_idx else 0.0
        )
        long_mask = [len(t or "") >= 120 for t in texts_val]
        long_f1 = 0.0
        if any(long_mask):
            yt = [prim_true[i] for i, m in enumerate(long_mask) if m]
            yp = [prim_pred[i] for i, m in enumerate(long_mask) if m]
            long_f1 = float(_f1(yt, yp, labels=list(EKMAN_LABELS), average="macro", zero_division=0))
        baseline_bundle = {
            "multilabel_f1_macro": float(tfidf_rep["multilabel"]["f1_macro"]),
            "primary_f1_macro": float(tfidf_rep["primary_f1_macro"]),
            "recall_medo_primary": _rec("medo"),
            "recall_nojo_primary": _rec("nojo"),
            "neutro_primary_accuracy": neut_acc,
            "primary_f1_macro_long": long_f1,
            "abstention_rate": 0.0,
            "mean_confidence_on_primary_errors": 0.0,
            "primary_policy": "max_prob",  # baseline sempre devolve primária
        }
        baseline_ok, baseline_fails = passes_hard_constraints(baseline_bundle)
        baseline_val = {
            "family": "baseline_tfidf",
            "selection_score": selection_score(baseline_bundle),
            "passes_hard_constraints": baseline_ok,
            "constraint_failures": baseline_fails,
            "bundle": baseline_bundle,
            "val_multilabel": tfidf_rep["multilabel"],
            "primary_f1_macro": tfidf_rep["primary_f1_macro"],
        }
        logger.info(
            "Baseline TF-IDF val score=%.4f ok=%s",
            baseline_val["selection_score"],
            baseline_ok,
        )

    approved_winner: dict[str, Any] | None = None
    if eligible:
        best_sbert = max(eligible, key=lambda c: c["selection_score"])
        beats_baseline = True
        if baseline_val is not None:
            beats_baseline = best_sbert["selection_score"] > baseline_val["selection_score"]
        if beats_baseline:
            approved_winner = best_sbert
        else:
            logger.warning(
                "Melhor SBERT elegível (score=%.4f) não supera baseline (%.4f). Sem cutover.",
                best_sbert["selection_score"],
                baseline_val["selection_score"],
            )
    else:
        logger.warning("Nenhum candidato SBERT passou nas restrições duras. Sem vencedor aprovado.")

    win_pipe = None
    if approved_winner is not None:
        win_pipe = EmotionSbertPipeline.load(out_dir / f"head_{approved_winner['head_kind']}")
        win_pipe.primary_policy = approved_winner["primary_policy"]
        win_pipe.thresholds_ = np.asarray(
            [approved_winner["thresholds"][lab] for lab in EKMAN_LABELS], dtype=np.float64
        )
        win_pipe.save(out_dir)
    elif eligible:
        # Materializa o melhor SBERT elegível para avaliação de teste report-only,
        # sem marcá-lo como aprovado para integração.
        best_sbert = max(eligible, key=lambda c: c["selection_score"])
        win_pipe = EmotionSbertPipeline.load(out_dir / f"head_{best_sbert['head_kind']}")
        win_pipe.primary_policy = best_sbert["primary_policy"]
        win_pipe.thresholds_ = np.asarray(
            [best_sbert["thresholds"][lab] for lab in EKMAN_LABELS], dtype=np.float64
        )
        win_pipe.save(out_dir / "best_sbert_not_approved")
    else:
        # Sem elegíveis: grava o de maior score só para inspeção, pasta explícita.
        best_any = max(candidates, key=lambda c: c["selection_score"])
        win_pipe = EmotionSbertPipeline.load(out_dir / f"head_{best_any['head_kind']}")
        win_pipe.primary_policy = best_any["primary_policy"]
        win_pipe.thresholds_ = np.asarray(
            [best_any["thresholds"][lab] for lab in EKMAN_LABELS], dtype=np.float64
        )
        win_pipe.save(out_dir / "best_sbert_not_approved")

    selection_report = {
        "weights": SELECTION_WEIGHTS,
        "candidates": [
            {
                "head_kind": c["head_kind"],
                "primary_policy": c["primary_policy"],
                "selection_score": c["selection_score"],
                "passes_hard_constraints": c["passes_hard_constraints"],
                "constraint_failures": c["constraint_failures"],
                "val_multilabel_f1_macro": c["val"]["multilabel"]["f1_macro"],
                "val_primary_f1_macro": c["val"]["primary"]["primary_f1_macro"],
                "val_recall_medo": c["val"]["primary"]["recall_medo_primary"],
                "val_recall_nojo": c["val"]["primary"]["recall_nojo_primary"],
                "val_neutro_acc": c["val"]["primary"]["neutro_primary_accuracy"],
                "val_abstention_rate": c["val"]["primary"]["abstention_rate"],
            }
            for c in candidates
        ],
        "baseline_tfidf_validation": baseline_val,
        "winner": None
        if approved_winner is None
        else {
            "head_kind": approved_winner["head_kind"],
            "primary_policy": approved_winner["primary_policy"],
            "selection_score": approved_winner["selection_score"],
            "thresholds": approved_winner["thresholds"],
            "selected_on": "validation_only",
            "holdout_used": False,
            "test_used_for_selection": False,
            "beats_baseline": True,
            "reason": (
                f"Maior selection_score entre SBERT elegíveis "
                f"({approved_winner['selection_score']}) e superior à baseline "
                f"({None if baseline_val is None else baseline_val['selection_score']})."
            ),
        },
        "approved": approved_winner is not None,
        "rejection_reason": None
        if approved_winner is not None
        else (
            "Nenhum candidato SBERT passou nas restrições duras."
            if not eligible
            else "Melhor SBERT elegível não superou a baseline TF-IDF no selection_score."
        ),
    }
    (out_dir / "val_selection_report.json").write_text(
        json.dumps(selection_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    test_rep = None
    if not skip_test_eval and win_pipe is not None:
        # Uma única avaliação no teste após congelar decisões de validação.
        eval_pipe = win_pipe
        if approved_winner is not None:
            eval_dir = out_dir
        else:
            eval_dir = out_dir / "best_sbert_not_approved"
            eval_pipe = EmotionSbertPipeline.load(eval_dir)
        test_rep = evaluate_pipeline(eval_pipe, test_df, X_test)
        (out_dir / "test_report.json").write_text(
            json.dumps(test_rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    manifest = {
        "experiment": "emotion-v2-candidate-sbert",
        "architecture": "SBERT E5-small frozen (384-D, query: prefix, L2-norm) + multilabel head (BCEWithLogits)",
        "sbert_model": DEFAULT_MODEL,
        "seed": seed,
        "data_dir": str(data_dir),
        "output_dir": str(out_dir),
        "heads_trained": list(heads),
        "policies_swept_on_validation": list(policies),
        "winner": selection_report["winner"],
        "approved": selection_report["approved"],
        "rejection_reason": selection_report.get("rejection_reason"),
        "hyperparameters": {
            "epochs": epochs,
            "lr": lr,
            "batch_size": batch_size,
            "hidden_dim": hidden_dim,
            "dropout": dropout,
            "patience": patience,
            "loss": "BCEWithLogitsLoss+pos_weight",
            "pos_weight_rule": "clip(sqrt(neg/pos), 1, 30)",
            "threshold_rule": "per-class max F1 on validation PR curve",
        },
        "imbalance_strategy": [
            "pos_weight in BCE",
            "independent validation thresholds",
            "early stopping on val multilabel F1-macro@0.5",
            "no text oversampling",
        ],
        "neutrality_and_abstention": {
            "neutro_is_label": True,
            "abstention_policies": ["max_prob_active", "relative_threshold"],
            "abstention_semantics": "primary_emotion=null when abstained; uncertainty preserved",
            "false_emotion_on_neutro_tracked": True,
        },
        "baseline_preserved": str(BASELINE_DIR / "emotion_classifier.joblib"),
        "holdout_path_ignored": str(HOLDOUT_PATH),
        "dry_run": dry_run,
        "does_not_overwrite": [
            "dist/emotion_classifier.joblib",
            "dist/emotion-v2/baseline_tfidf/**",
            "dist/theme-v2/**",
        ],
    }
    (out_dir / ARTIFACT_MANIFEST).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    val_for_metrics = None
    if approved_winner is not None:
        val_for_metrics = approved_winner["val"]
    elif eligible:
        val_for_metrics = max(eligible, key=lambda c: c["selection_score"])["val"]
    else:
        val_for_metrics = max(candidates, key=lambda c: c["selection_score"])["val"]
    (out_dir / "emotion_metrics.json").write_text(
        json.dumps(
            {
                "selection": selection_report["winner"],
                "approved": selection_report["approved"],
                "rejection_reason": selection_report.get("rejection_reason"),
                "validation_selected_or_best": val_for_metrics,
                "baseline_tfidf_validation": baseline_val,
                "test": test_rep,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return {"manifest": manifest, "selection": selection_report, "test": test_rep}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Treina candidato Emotion-v2 SBERT multirrótulo.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--heads", nargs="+", default=list(HEAD_KINDS), choices=list(HEAD_KINDS))
    parser.add_argument(
        "--policies",
        nargs="+",
        default=list(PRIMARY_POLICIES),
        choices=list(PRIMARY_POLICIES),
    )
    parser.add_argument("--epochs", type=int, default=25)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--hidden-dim", type=int, default=128)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--patience", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--sbert-batch-size", type=int, default=64)
    parser.add_argument("--force-embeddings", action="store_true")
    parser.add_argument(
        "--skip-test-eval",
        action="store_true",
        help="Congela seleção na validação sem tocar no teste (útil em dry-run).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Subamostra + poucas épocas; não é o treino completo autorizado depois.",
    )
    args = parser.parse_args()

    result = train_candidate(
        args.data_dir,
        args.output_dir,
        heads=args.heads,  # type: ignore[arg-type]
        policies=args.policies,  # type: ignore[arg-type]
        epochs=args.epochs,
        lr=args.lr,
        batch_size=args.batch_size,
        hidden_dim=args.hidden_dim,
        dropout=args.dropout,
        patience=args.patience,
        seed=args.seed,
        sbert_batch_size=args.sbert_batch_size,
        force_embeddings=args.force_embeddings,
        skip_test_eval=args.skip_test_eval,
        dry_run=args.dry_run,
    )
    print(json.dumps(result["selection"]["winner"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
