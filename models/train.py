"""Compare Torch, from-scratch NumPy and majority baseline on disjoint source families.

Synthetic reference labels are unreviewed. Results are preliminary agreement,
not clinical validation or evidence of performance on real diaries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import joblib
import mlflow
import numpy as np
import torch
from sklearn.dummy import DummyClassifier
from sklearn.metrics import classification_report, f1_score
from torch import nn

from data.split import grouped_kfold_splits, stratified_split_dataset
from data.synthetic_generator import get_boundary_rows, infer_template_group
from mlops.tracker import MLFlowTracker
from models.embedder import PORTUGUESE_STOPWORDS, ClinicalTextEmbedder
from models.numpy_mlp import NumpyClinicalMLP
from models.sbert_embedder import DEFAULT_MODEL as DEFAULT_SBERT_MODEL
from models.sbert_embedder import SBERTEmbedder
from models.torch_mlp import THEME_CLASSES, ClinicalThemeMLP, compute_ece

logger = logging.getLogger(__name__)
THEME_TO_IDX = {theme: idx for idx, theme in enumerate(THEME_CLASSES)}
IDX_TO_THEME = dict(enumerate(THEME_CLASSES))


def load_dataset_rows(data_path: str | Path | Sequence[str | Path]) -> list[dict[str, Any]]:
    paths = [data_path] if isinstance(data_path, (str, Path)) else list(data_path)
    if not paths:
        raise ValueError("At least one dataset path is required")
    result = []
    seen_ids: set[str] = set()
    for path_value in paths:
        path = Path(path_value)
        if not path.exists():
            raise FileNotFoundError(f"Dataset not found: {path}; generate it explicitly first")
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"Dataset must be a nonempty list: {path}")
        for i, row in enumerate(rows):
            text = row.get("texto") or row.get("text", "")
            label = row.get("macro_tema") or row.get("expected", {}).get("tema")
            record_id = str(row.get("id", f"{path}:{i}"))
            if (
                not isinstance(text, str)
                or not text.strip()
                or label not in THEME_TO_IDX
                or record_id in seen_ids
            ):
                raise ValueError(f"Invalid text, duplicate ID, or unknown label at row {i} in {path}")
            seen_ids.add(record_id)
            result.append({**row, "id": record_id, "texto": text, "macro_tema": label})
    return result


def load_dataset_records(data_path: str | Path | Sequence[str | Path]) -> tuple[list[str], list[int]]:
    """Compatibility helper; the CLI also preserves groups and IDs via load_dataset_rows."""
    rows = load_dataset_rows(data_path)
    return [row["texto"] for row in rows], [THEME_TO_IDX[row["macro_tema"]] for row in rows]


def _metrics(y_true, predictions) -> dict[str, Any]:
    return {
        "accuracy": float(np.mean(np.asarray(y_true) == predictions)),
        "macro_f1": float(
            f1_score(
                y_true,
                predictions,
                labels=list(range(len(THEME_CLASSES))),
                average="macro",
                zero_division=0,
            )
        ),
        "classification_report": classification_report(
            y_true,
            predictions,
            labels=list(range(len(THEME_CLASSES))),
            target_names=THEME_CLASSES,
            output_dict=True,
            zero_division=0,
        ),
    }


def _policy(probs: np.ndarray, threshold: float, min_margin: float = 0.0):
    preds = probs.argmax(axis=1)
    abstained = probs.max(axis=1) < threshold
    if min_margin > 0.0 and probs.shape[1] > 1:
        sorted_probs = np.sort(probs, axis=1)
        margins = sorted_probs[:, -1] - sorted_probs[:, -2]
        abstained = abstained | (margins < min_margin)
    preds[abstained] = len(THEME_CLASSES) - 1
    return preds, abstained


def _evaluate(probs, labels, threshold, min_margin: float = 0.0):
    predictions, abstained = _policy(probs, threshold, min_margin=min_margin)
    return {
        "threshold_policy": {
            **_metrics(labels, predictions),
            "abstention_count": int(abstained.sum()),
            "determined_coverage": float(1 - abstained.mean()),
        },
        "argmax_only": _metrics(labels, probs.argmax(axis=1)),
    }


def _optimize_abstention(val_probs: np.ndarray, y_val: np.ndarray) -> tuple[float, float]:
    """Seleciona limiar (>= 0.45) e margem mínima na validação maximizando macro-F1."""
    best_t, best_margin = 0.45, 0.05
    best_key = (-1.0, -1.0, -1.0)
    for t in np.linspace(0.45, 0.70, 26):
        t_val = round(float(t), 2)
        for margin in (0.0, 0.05, 0.10, 0.15):
            res = _evaluate(val_probs, y_val, t_val, min_margin=margin)["threshold_policy"]
            key = (
                float(res["macro_f1"]),
                float(res["accuracy"]),
                float(res["determined_coverage"]),
            )
            if key > best_key:
                best_key = key
                best_t, best_margin = t_val, margin
    return best_t, best_margin


def _optimize_threshold(val_probs: np.ndarray, y_val: np.ndarray) -> float:
    """Compatibilidade: retorna apenas o limiar ótimo com piso 0.35."""
    return _optimize_abstention(val_probs, y_val)[0]


def _run_grouped_kfold(
    rows: list[dict[str, Any]],
    labels: list[int],
    vectorizer: ClinicalTextEmbedder | SBERTEmbedder,
    embedder_kind: str,
    n_splits: int,
    epochs: int,
    batch_size: int,
    lr: float,
    weight_decay: float,
    dropout_rate: float,
    hidden_dim1: int,
    hidden_dim2: int,
    norm_type: str,
    label_smoothing: float,
    class_weight: str,
    lr_scheduler: str,
    early_stopping_patience: int,
    random_state: int,
) -> dict[str, Any]:
    """Avalia a variância do MLP em k folds agrupados por família de origem."""
    folds = grouped_kfold_splits(rows, n_splits=n_splits, random_state=random_state)
    precomputed = (
        vectorizer.transform([r["texto"] for r in rows], normalize=True)
        if embedder_kind == "sbert"
        else None
    )
    fold_metrics: list[dict[str, float]] = []
    for fold_idx, (tr_rows, va_rows) in enumerate(folds):
        tr_idx = [r["row_index"] for r in tr_rows]
        va_idx = [r["row_index"] for r in va_rows]
        y_tr = np.asarray([labels[i] for i in tr_idx])
        y_va = np.asarray([labels[i] for i in va_idx])
        if precomputed is not None:
            x_tr, x_va = precomputed[tr_idx], precomputed[va_idx]
        else:
            fold_vec = ClinicalTextEmbedder(
                embedding_dim=vectorizer.embedding_dim,
                max_features=vectorizer.max_features,
                stop_words=PORTUGUESE_STOPWORDS,
                random_state=random_state + fold_idx,
                init_strategy=vectorizer.init_strategy,  # type: ignore[arg-type]
                use_idf_weighting=True,
            )
            fold_vec.fit([rows[i]["texto"] for i in tr_idx])
            x_tr = fold_vec.transform([rows[i]["texto"] for i in tr_idx], normalize=True)
            x_va = fold_vec.transform([rows[i]["texto"] for i in va_idx], normalize=True)

        torch.manual_seed(random_state + fold_idx)
        fold_model = ClinicalThemeMLP(
            input_dim=x_tr.shape[1],
            hidden_dim1=hidden_dim1,
            hidden_dim2=hidden_dim2,
            num_classes=len(THEME_CLASSES),
            dropout_rate=dropout_rate,
            norm_type=norm_type,  # type: ignore[arg-type]
        )
        opt = torch.optim.AdamW(fold_model.parameters(), lr=lr, weight_decay=weight_decay)
        sched = (
            torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, epochs), eta_min=lr * 0.02)
            if lr_scheduler == "cosine"
            else None
        )
        w_tensor = None
        if class_weight == "balanced":
            counts = np.maximum(np.bincount(y_tr, minlength=len(THEME_CLASSES)).astype(np.float32), 1.0)
            w_tensor = torch.tensor(len(y_tr) / (len(THEME_CLASSES) * counts), dtype=torch.float32)
        crit = nn.CrossEntropyLoss(weight=w_tensor, label_smoothing=label_smoothing)
        x_tr_t, y_tr_t = torch.tensor(x_tr, dtype=torch.float32), torch.tensor(y_tr, dtype=torch.long)
        x_va_t = torch.tensor(x_va, dtype=torch.float32)
        dl = torch.utils.data.DataLoader(
            torch.utils.data.TensorDataset(x_tr_t, y_tr_t),
            batch_size=batch_size,
            shuffle=True,
            generator=torch.Generator().manual_seed(random_state + fold_idx),
        )
        best_f1, best_acc, no_imp = -1.0, 0.0, 0
        for _ in range(epochs):
            fold_model.train()
            for bx, by in dl:
                opt.zero_grad()
                crit(fold_model(bx), by).backward()
                torch.nn.utils.clip_grad_norm_(fold_model.parameters(), max_norm=1.0)
                opt.step()
            if sched is not None:
                sched.step()
            fold_model.eval()
            with torch.no_grad():
                probs = torch.softmax(fold_model(x_va_t), dim=1).numpy()
            m = _metrics(y_va, probs.argmax(axis=1))
            if m["macro_f1"] > best_f1:
                best_f1, best_acc, no_imp = float(m["macro_f1"]), float(m["accuracy"]), 0
            else:
                no_imp += 1
            if early_stopping_patience > 0 and no_imp >= early_stopping_patience:
                break
        fold_metrics.append({"fold": float(fold_idx + 1), "accuracy": best_acc, "macro_f1": best_f1})

    accs = [m["accuracy"] for m in fold_metrics]
    f1s = [m["macro_f1"] for m in fold_metrics]
    return {
        "n_splits": n_splits,
        "accuracy_mean": float(np.mean(accs)),
        "accuracy_std": float(np.std(accs)),
        "macro_f1_mean": float(np.mean(f1s)),
        "macro_f1_std": float(np.std(f1s)),
        "fold_metrics": fold_metrics,
    }


def train_theme_classifier(
    texts: list[str],
    labels: list[int],
    epochs: int = 40,
    batch_size: int = 32,
    lr: float = 0.005,
    weight_decay: float = 1e-3,
    random_state: int = 42,
    experiment_name: str = "Theme_MLP_Preliminary",
    dist_dir: str | Path = "dist",
    tracking_uri: str | None = None,
    groups: list[str] | None = None,
    record_ids: list[str] | None = None,
    threshold: float | None = None,
    min_margin: float | None = None,
    cv_folds: int = 0,
    numpy_lr: float = 0.25,
    max_features: int = 3000,
    init_strategy: str = "svd",
    embedder: Literal["clinical", "sbert"] = "sbert",
    sbert_model: str = DEFAULT_SBERT_MODEL,
    sbert_batch_size: int = 64,
    norm_type: Literal["batch_norm", "layer_norm", "rms_norm", "none"] = "batch_norm",
    label_smoothing: float = 0.02,
    class_weight: Literal["none", "balanced"] = "none",
    dropout_rate: float = 0.3,
    hidden_dim1: int = 128,
    hidden_dim2: int = 64,
    lr_scheduler: Literal["none", "cosine", "plateau"] = "cosine",
    early_stopping_patience: int = 15,
    pre_splits: tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]
    | None = None,
) -> dict[str, Any]:
    """Select both neural checkpoints on validation; inspect test only afterwards.

    Legacy calls infer known template families and exact duplicates. External
    paraphrases require explicit source-family groups from the caller.

    If ``pre_splits`` is provided (train, validation, test rows with ``id``),
    the internal stratified split is skipped and those partitions are used.
    """
    n = len(texts)
    if n != len(labels) or not n or epochs < 1 or batch_size < 1:
        raise ValueError("Nonempty aligned data and positive epochs/batch_size required")
    if groups is not None and len(groups) != n or record_ids is not None and len(record_ids) != n:
        raise ValueError("Group and record IDs must align with texts")
    if (
        (threshold is not None and not 0 <= threshold <= 1)
        or (min_margin is not None and not 0 <= min_margin <= 1)
        or lr <= 0
        or numpy_lr <= 0
    ):
        raise ValueError("Invalid threshold, min_margin, or learning rate")
    if (
        not 0 <= dropout_rate < 1
        or hidden_dim1 < 1
        or hidden_dim2 < 1
        or early_stopping_patience < 0
    ):
        raise ValueError("Invalid architecture or training regularization parameter")
    if any(label not in IDX_TO_THEME for label in labels):
        raise ValueError("Unknown class index")
    rows = [
        {
            "id": record_ids[i] if record_ids else f"row_{i}",
            "texto": text,
            "macro_tema": IDX_TO_THEME[labels[i]],
            "group_id": groups[i] if groups else infer_template_group(text),
            "row_index": i,
        }
        for i, text in enumerate(texts)
    ]
    if len({row["id"] for row in rows}) != n:
        raise ValueError("Record IDs must be unique")
    if pre_splits is not None:
        id_to_index = {row["id"]: row["row_index"] for row in rows}
        mapped_splits: list[list[dict[str, Any]]] = []
        seen: set[str] = set()
        for part_name, part in zip(("train", "validation", "test"), pre_splits, strict=True):
            if not part:
                raise ValueError(f"Pre-split {part_name} is empty")
            mapped: list[dict[str, Any]] = []
            for item in part:
                record_id = str(item["id"])
                if record_id not in id_to_index:
                    raise ValueError(f"Pre-split id not in corpus: {record_id}")
                if record_id in seen:
                    raise ValueError(f"Pre-split id repeated across splits: {record_id}")
                seen.add(record_id)
                mapped.append(rows[id_to_index[record_id]])
            mapped_splits.append(mapped)
        if len(seen) != n:
            raise ValueError("Pre-splits must cover each corpus id exactly once")
        train_rows, val_rows, test_rows = mapped_splits
    else:
        train_rows, val_rows, test_rows = stratified_split_dataset(
            rows, random_state=random_state
        )
    splits = (train_rows, val_rows, test_rows)
    indexes = [[row["row_index"] for row in split] for split in splits]
    y_train, y_val, y_test = [np.asarray(labels)[idx] for idx in indexes]

    if embedder == "sbert":
        # Encoder pré-treinado e congelado: fit() é no-op, então não há vazamento
        # entre treino/validação/teste.
        vectorizer: ClinicalTextEmbedder | SBERTEmbedder = SBERTEmbedder(
            model_name=sbert_model,
            batch_size=sbert_batch_size,
            normalize_default=True,
        )
    else:
        vectorizer = ClinicalTextEmbedder(
            embedding_dim=128,
            max_features=max_features,
            stop_words=PORTUGUESE_STOPWORDS,
            random_state=random_state,
            init_strategy=init_strategy,  # type: ignore[arg-type]
            use_idf_weighting=True,
        )

    vectorizer.fit([texts[i] for i in indexes[0]])
    x_train = vectorizer.transform([texts[i] for i in indexes[0]], normalize=True)
    x_val, x_test = [
        vectorizer.transform([texts[i] for i in idx], normalize=True) for idx in indexes[1:]
    ]

    x_train_t = torch.tensor(x_train, dtype=torch.float32)
    x_val_t = torch.tensor(x_val, dtype=torch.float32)
    x_test_t = torch.tensor(x_test, dtype=torch.float32)

    torch.manual_seed(random_state)
    model = ClinicalThemeMLP(
        input_dim=vectorizer.embedding_dim,
        hidden_dim1=hidden_dim1,
        hidden_dim2=hidden_dim2,
        num_classes=len(THEME_CLASSES),
        dropout_rate=dropout_rate,
        vocab_size=None,
        norm_type=norm_type,
    )

    numpy_model = NumpyClinicalMLP(
        in_dim=x_train.shape[1],
        h1=64,
        out_dim=len(THEME_CLASSES),
        lr=numpy_lr,
        random_state=random_state,
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    scheduler: torch.optim.lr_scheduler.LRScheduler | torch.optim.lr_scheduler.ReduceLROnPlateau | None = None
    if lr_scheduler == "cosine":
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            optimizer, T_max=max(1, epochs), eta_min=lr * 0.02
        )
    elif lr_scheduler == "plateau":
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer, mode="max", factor=0.5, patience=4, min_lr=lr * 0.01
        )

    weight_tensor = None
    if class_weight == "balanced":
        counts = np.bincount(y_train, minlength=len(THEME_CLASSES)).astype(np.float32)
        counts = np.maximum(counts, 1.0)
        weights = len(y_train) / (len(THEME_CLASSES) * counts)
        weight_tensor = torch.tensor(weights, dtype=torch.float32)

    criterion = nn.CrossEntropyLoss(weight=weight_tensor, label_smoothing=label_smoothing)
    target_t = torch.tensor(y_train, dtype=torch.long)
    val_target_t = torch.tensor(y_val, dtype=torch.long)
    loader = torch.utils.data.DataLoader(
        torch.utils.data.TensorDataset(x_train_t, target_t),
        batch_size=batch_size,
        shuffle=True,
        generator=torch.Generator().manual_seed(random_state),
    )
    dist = Path(dist_dir)
    dist.mkdir(parents=True, exist_ok=True)
    tracker = MLFlowTracker(experiment_name=experiment_name, tracking_uri=tracking_uri)
    baseline = DummyClassifier(strategy="most_frequent").fit(x_train, y_train)
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    manifest = {
        "dataset_sha256": hashlib.sha256(
            json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest(),
        "code_commit": commit,
        "source_sha256": {
            str(path.relative_to(Path(__file__).resolve().parent.parent)): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in (
                Path(__file__).resolve(),
                Path(__file__).resolve().with_name("embedder.py"),
                Path(__file__).resolve().with_name("sbert_embedder.py"),
                Path(__file__).resolve().with_name("numpy_mlp.py"),
                Path(__file__).resolve().with_name("torch_mlp.py"),
                Path(__file__).resolve().parent.parent / "data" / "taxonomy.py",
                Path(__file__).resolve().parent.parent / "data" / "split.py",
                Path(__file__).resolve().parent.parent / "data" / "synthetic_generator.py",
            )
        },
        "seed": random_state,
        "classes": THEME_CLASSES,
        "split_policy": "class-aware source/template groups; approximate 70/15/15",
        "reference_status": "experimental reference labels; held-out split is not independent annotation or clinical validation",
        "grouping_limit": "known templates and exact duplicates; external paraphrases need groups",
        "threshold": threshold,
        "numpy_lr": numpy_lr,
        "norm_type": norm_type,
        "label_smoothing": label_smoothing,
        "class_weight": class_weight,
        "dropout_rate": dropout_rate,
        "hidden_layers": [hidden_dim1, hidden_dim2],
        "lr_scheduler": lr_scheduler,
        "early_stopping_patience": early_stopping_patience,
        "splits": {
            name: [{k: row[k] for k in ("id", "group_id", "macro_tema")} for row in split]
            for name, split in zip(("train", "validation", "test"), splits, strict=True)
        },
        "vectorizer": vectorizer.get_params(),
    }
    with mlflow.start_run(run_name="Grouped_Comparison") as run:
        tracker.log_params(
            {
                "seed": random_state,
                "dataset_sha256": manifest["dataset_sha256"],
                "input_dim": x_train.shape[1],
                "embedder": embedder,
                "sbert_model": sbert_model if embedder == "sbert" else None,
                "norm_type": norm_type,
                "label_smoothing": label_smoothing,
                "class_weight": class_weight,
                "dropout_rate": dropout_rate,
                "hidden_layers": [hidden_dim1, hidden_dim2],
                "numpy_hidden_units": 64,
                "threshold": threshold,
                "epochs": epochs,
                "batch_size": batch_size,
                "learning_rate": lr,
                "lr_scheduler": lr_scheduler,
                "early_stopping_patience": early_stopping_patience,
                "numpy_lr": numpy_lr,
                "weight_decay": weight_decay,
                "train_samples": len(y_train),
                "val_samples": len(y_val),
                "test_samples": len(y_test),
            }
        )
        best_torch, best_numpy = None, None
        best_scores = [-1.0, -1.0]
        best_epochs = [0, 0]
        epochs_no_improve = 0
        history = []
        for epoch in range(1, epochs + 1):
            model.train()
            train_loss = 0.0
            for bx, by in loader:
                optimizer.zero_grad()
                loss = criterion(model(bx), by)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
                optimizer.step()
                train_loss += loss.item() * len(bx)
            numpy_loss = numpy_model.fit(x_train, y_train, epochs=1, batch_size=batch_size)[0]
            model.eval()
            with torch.no_grad():
                logits = model(x_val_t)
                val_loss = criterion(logits, val_target_t).item()
                torch_probs = torch.softmax(logits, dim=1).numpy()
            numpy_probs = numpy_model.predict_proba(x_val)
            numpy_val_loss = numpy_model.compute_loss(
                numpy_probs, np.eye(len(THEME_CLASSES))[y_val]
            )
            scores = [
                _metrics(y_val, p.argmax(axis=1))["macro_f1"]
                for p in (torch_probs, numpy_probs)
            ]
            if isinstance(scheduler, torch.optim.lr_scheduler.ReduceLROnPlateau):
                scheduler.step(scores[0])
            elif scheduler is not None:
                scheduler.step()
            metrics = {
                "train_loss": train_loss / len(y_train),
                "val_loss": val_loss,
                "val_macro_f1": scores[0],
                "numpy_train_loss": numpy_loss,
                "numpy_val_loss": numpy_val_loss,
                "numpy_val_macro_f1": scores[1],
                "lr": float(optimizer.param_groups[0]["lr"]),
            }
            tracker.log_metrics(metrics, step=epoch)
            history.append({"epoch": epoch, **metrics})
            if (epoch > 1 or epochs <= 3) and scores[0] > best_scores[0]:
                best_scores[0], best_epochs[0] = scores[0], epoch
                best_torch = {k: v.cpu().clone() for k, v in model.state_dict().items()}
                epochs_no_improve = 0
            elif epoch > 1 or epochs <= 3:
                epochs_no_improve += 1
            if scores[1] > best_scores[1]:
                best_scores[1], best_epochs[1] = scores[1], epoch
                best_numpy = {k: getattr(numpy_model, k).copy() for k in ("W1", "b1", "W2", "b2")}
            if early_stopping_patience > 0 and epochs_no_improve >= early_stopping_patience:
                logger.info(
                    "Early stopping na época %d (melhor val_macro_f1=%.4f na época %d).",
                    epoch,
                    best_scores[0],
                    best_epochs[0],
                )
                break
        model.load_state_dict(best_torch)
        for key, value in best_numpy.items():
            setattr(numpy_model, key, value)

        # Calibração de Probabilidades via Temperature Scaling (Guo et al., 2017)
        optimal_temp = 1.0
        try:
            with torch.no_grad():
                val_raw_logits = model(x_val_t)
            optimal_temp = model.calibrate_temperature(val_raw_logits, val_target_t)
        except (RuntimeError, ValueError):
            optimal_temp = 1.0

        with torch.no_grad():
            val_uncalibrated_probs = torch.softmax(val_raw_logits, dim=1).numpy()
            val_calibrated_probs = model.predict_proba(x_val_t, apply_temperature=True).numpy()
        if threshold is None or min_margin is None:
            opt_t, opt_m = _optimize_abstention(val_calibrated_probs, y_val)
            selected_threshold = opt_t if threshold is None else float(threshold)
            selected_margin = opt_m if min_margin is None else float(min_margin)
        else:
            selected_threshold = float(threshold)
            selected_margin = float(min_margin)
        with torch.no_grad():
            model.optimal_threshold.copy_(torch.tensor([selected_threshold]))
            model.min_margin.copy_(torch.tensor([selected_margin]))
        manifest["threshold"] = selected_threshold
        manifest["min_margin"] = selected_margin
        tracker.log_params(
            {"optimal_threshold": selected_threshold, "min_margin": selected_margin}
        )
        val_eval = _evaluate(
            val_calibrated_probs, y_val, selected_threshold, min_margin=selected_margin
        )
        val_ece_uncalibrated = compute_ece(val_uncalibrated_probs, y_val)
        val_ece_calibrated = compute_ece(val_calibrated_probs, y_val)
        val_th_report = val_eval["threshold_policy"]["classification_report"]

        with torch.no_grad():
            test_logits = model(x_test_t)
            uncalibrated_test_probs = torch.softmax(test_logits, dim=1).numpy()
            torch_probs = model.predict_proba(x_test_t, apply_temperature=True).numpy()
            test_loss = criterion(test_logits, torch.tensor(y_test, dtype=torch.long)).item()

        ece_uncalibrated = compute_ece(uncalibrated_test_probs, y_test)
        ece_calibrated = compute_ece(torch_probs, y_test)

        cv_summary = (
            _run_grouped_kfold(
                rows=rows,
                labels=labels,
                vectorizer=vectorizer,
                embedder_kind=embedder,
                n_splits=cv_folds,
                epochs=epochs,
                batch_size=batch_size,
                lr=lr,
                weight_decay=weight_decay,
                dropout_rate=dropout_rate,
                hidden_dim1=hidden_dim1,
                hidden_dim2=hidden_dim2,
                norm_type=norm_type,
                label_smoothing=label_smoothing,
                class_weight=class_weight,
                lr_scheduler=lr_scheduler,
                early_stopping_patience=early_stopping_patience,
                random_state=random_state,
            )
            if cv_folds >= 2
            else None
        )

        comparison = {
            "reference_status": manifest["reference_status"],
            "optimal_threshold": selected_threshold,
            "min_margin": selected_margin,
            "torch": _evaluate(
                torch_probs, y_test, selected_threshold, min_margin=selected_margin
            ),
            "torch_validation": val_eval,
            "numpy": _evaluate(
                numpy_model.predict_proba(x_test),
                y_test,
                selected_threshold,
                min_margin=selected_margin,
            ),
            "majority_baseline": _metrics(y_test, baseline.predict(x_test)),
            "calibration": {
                "temperature": optimal_temp,
                "val_ece_before": val_ece_uncalibrated,
                "val_ece_after": val_ece_calibrated,
                "ece_before": ece_uncalibrated,
                "ece_after": ece_calibrated,
            },
            **({"cv_summary": cv_summary} if cv_summary is not None else {}),
        }
        operational = comparison["torch"]["threshold_policy"]
        final = comparison["torch"]["argmax_only"]
        manifest["calibration"] = comparison["calibration"]
        manifest["best_checkpoint_epochs"] = dict(zip(("torch", "numpy"), best_epochs, strict=True))

        tracker.log_metrics(
            {
                "final_test_macro_f1": final["macro_f1"],
                "final_test_acc": final["accuracy"],
                "final_test_loss": test_loss,
                "threshold_test_macro_f1": operational["macro_f1"],
                "threshold_test_acc": operational["accuracy"],
                "torch_test_argmax_macro_f1": comparison["torch"]["argmax_only"]["macro_f1"],
                "numpy_test_macro_f1": comparison["numpy"]["threshold_policy"]["macro_f1"],
                "majority_test_macro_f1": comparison["majority_baseline"]["macro_f1"],
                "temperature": optimal_temp,
                "ece_uncalibrated": ece_uncalibrated,
                "ece_calibrated": ece_calibrated,
                "val_ece_uncalibrated": val_ece_uncalibrated,
                "val_ece_calibrated": val_ece_calibrated,
                "val_threshold_macro_f1": val_eval["threshold_policy"]["macro_f1"],
                "val_threshold_acc": val_eval["threshold_policy"]["accuracy"],
                "val_determined_coverage": val_eval["threshold_policy"]["determined_coverage"],
                "val_vinculos_recall": val_th_report["vinculos"]["recall"],
                "val_desempenho_recall": val_th_report["desempenho"]["recall"],
                "val_outros_f1": val_th_report["outros"]["f1-score"],
                "best_torch_epoch": float(best_epochs[0]),
                "best_numpy_epoch": float(best_epochs[1]),
            }
        )
        tracker.log_confusion_matrix(
            y_test,
            _policy(torch_probs, selected_threshold, min_margin=selected_margin)[0],
            THEME_CLASSES,
            dist,
        )
        tracker.log_metrics(
            {"best_val_macro_f1": best_scores[0], "best_numpy_val_macro_f1": best_scores[1]}
        )
        documents = {
            "split_manifest.json": manifest,
            "comparison_report.json": comparison,
            "learning_curves.json": history,
            "classification_report.json": final["classification_report"],
            "threshold_classification_report.json": operational["classification_report"],
            "theme_classes.json": THEME_CLASSES,
        }
        for name, obj in documents.items():
            path = dist / name
            path.write_text(
                json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            tracker.log_artifact(path)
        torch.save(model.state_dict(), dist / "best_theme_mlp.pt")
        joblib.dump(vectorizer, dist / "theme_embedder.joblib")
        joblib.dump(vectorizer, dist / "tfidf_vectorizer.joblib")
        np.savez(dist / "best_numpy_mlp.npz", **best_numpy)
        for name in (
            "best_theme_mlp.pt",
            "theme_embedder.joblib",
            "tfidf_vectorizer.joblib",
            "best_numpy_mlp.npz",
        ):
            tracker.log_artifact(dist / name)
        return {
            "run_id": run.info.run_id,
            "final_test_macro_f1": final["macro_f1"],
            "final_test_acc": final["accuracy"],
            "threshold_test_macro_f1": operational["macro_f1"],
            "threshold_test_acc": operational["accuracy"],
            "final_test_loss": test_loss,
            "torch_argmax_macro_f1": comparison["torch"]["argmax_only"]["macro_f1"],
            "best_val_macro_f1": best_scores[0],
            "val_threshold_macro_f1": val_eval["threshold_policy"]["macro_f1"],
            "val_threshold_acc": val_eval["threshold_policy"]["accuracy"],
            "val_ece_calibrated": val_ece_calibrated,
            "optimal_threshold": selected_threshold,
            "min_margin": selected_margin,
            "temperature": optimal_temp,
            "ece_calibrated": ece_calibrated,
            **({"cv_summary": cv_summary} if cv_summary is not None else {}),
            "model_path": str(dist / "best_theme_mlp.pt"),
            "vectorizer_path": str(dist / "theme_embedder.joblib"),
            "comparison": comparison,
            "manifest_path": str(dist / "split_manifest.json"),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_data_paths = [
        path
        for path in ("data/real_diaries.json", "data/synthetic/synthetic_diaries.json")
        if Path(path).exists()
    ]
    parser.add_argument("--data-path", nargs="+", default=default_data_paths)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=0.005)
    parser.add_argument("--weight-decay", type=float, default=1e-3)
    parser.add_argument("--numpy-lr", type=float, default=0.25)
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--min-margin", type=float, default=None)
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--no-boundary", action="store_true")
    parser.add_argument("--max-features", type=int, default=3000)
    parser.add_argument("--init-strategy", default="svd", choices=["gaussian", "svd"])
    parser.add_argument("--embedder", default="sbert", choices=["clinical", "sbert"])
    parser.add_argument("--sbert-model", default=DEFAULT_SBERT_MODEL)
    parser.add_argument("--sbert-batch-size", type=int, default=64)
    parser.add_argument(
        "--norm-type",
        default="batch_norm",
        choices=["batch_norm", "layer_norm", "rms_norm", "none"],
    )
    parser.add_argument("--label-smoothing", type=float, default=0.02)
    parser.add_argument("--class-weight", default="none", choices=["none", "balanced"])
    parser.add_argument("--dropout", type=float, default=0.3)
    parser.add_argument("--hidden-dim1", type=int, default=128)
    parser.add_argument("--hidden-dim2", type=int, default=64)
    parser.add_argument(
        "--lr-scheduler",
        default="cosine",
        choices=["none", "cosine", "plateau"],
    )
    parser.add_argument("--patience", type=int, default=15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dist-dir", default="dist")
    parser.add_argument(
        "--pre-split-dir",
        default=None,
        help="Directory with train.json/validation.json/test.json (skips internal split)",
    )
    parser.add_argument("--experiment-name", default="Theme_MLP_Preliminary")
    args = parser.parse_args()
    dist_path = Path(args.dist_dir).resolve()
    root_dist = Path(__file__).resolve().parent.parent / "dist"
    if args.pre_split_dir and dist_path == root_dist.resolve():
        raise SystemExit(
            "Recusado: treino com --pre-split-dir não pode sobrescrever dist/ da v1. "
            "Use --dist-dir dist/theme-v2/none ou dist/theme-v2/balanced."
        )
    rows = load_dataset_rows(args.data_path)
    if not args.no_boundary:
        seen_ids = {r["id"] for r in rows}
        rows.extend(r for r in get_boundary_rows() if r["id"] not in seen_ids)
    pre_splits = None
    if args.pre_split_dir:
        split_dir = Path(args.pre_split_dir)
        pre_splits = (
            json.loads((split_dir / "train.json").read_text(encoding="utf-8")),
            json.loads((split_dir / "validation.json").read_text(encoding="utf-8")),
            json.loads((split_dir / "test.json").read_text(encoding="utf-8")),
        )
    result = train_theme_classifier(
        [r["texto"] for r in rows],
        [THEME_TO_IDX[r["macro_tema"]] for r in rows],
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        weight_decay=args.weight_decay,
        numpy_lr=args.numpy_lr,
        threshold=args.threshold,
        min_margin=args.min_margin,
        cv_folds=args.cv_folds,
        max_features=args.max_features,
        init_strategy=args.init_strategy,
        embedder=args.embedder,
        sbert_model=args.sbert_model,
        sbert_batch_size=args.sbert_batch_size,
        norm_type=args.norm_type,
        label_smoothing=args.label_smoothing,
        class_weight=args.class_weight,
        dropout_rate=args.dropout,
        hidden_dim1=args.hidden_dim1,
        hidden_dim2=args.hidden_dim2,
        lr_scheduler=args.lr_scheduler,
        early_stopping_patience=args.patience,
        random_state=args.seed,
        experiment_name=args.experiment_name,
        dist_dir=args.dist_dir,
        groups=[r.get("group_id") or infer_template_group(r["texto"]) for r in rows],
        record_ids=[r.get("id", f"row_{i}") for i, r in enumerate(rows)],
        pre_splits=pre_splits,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
