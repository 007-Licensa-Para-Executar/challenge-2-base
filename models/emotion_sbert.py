"""Candidato Emotion-v2: SBERT E5 congelado + cabeça multirrótulo (sigmoid / BCE).

Não reutiliza Softmax da theme-v2. Entrada 384-D; sete saídas independentes.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import joblib
import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import f1_score, precision_recall_curve

from models.emotion_net import CLINICAL_PRIORITY, EKMAN_LABELS
from models.sbert_embedder import DEFAULT_MODEL, SBERTEmbedder

logger = logging.getLogger(__name__)

HeadKind = Literal["linear", "mlp"]
PrimaryPolicy = Literal["max_prob", "max_prob_active", "relative_threshold"]

ARTIFACT_MODEL = "emotion_sbert_head.pt"
ARTIFACT_META = "pipeline_meta.joblib"
ARTIFACT_THRESHOLDS = "thresholds.json"
ARTIFACT_MANIFEST = "train_manifest.json"


@dataclass
class PrimaryDecision:
    primary_emotion: str | None
    confidence: float
    relative_score: float | None
    detected_emotions: list[str]
    probabilities: dict[str, float]
    thresholds: dict[str, float]
    abstained: bool
    abstention_reason: str | None
    policy: str


class EmotionMultilabelHead(nn.Module):
    """Cabeça linear ou MLP → logits multirrótulo (sem Softmax)."""

    def __init__(
        self,
        input_dim: int = 384,
        n_labels: int = len(EKMAN_LABELS),
        head_kind: HeadKind = "mlp",
        hidden_dim: int = 128,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        self.input_dim = input_dim
        self.n_labels = n_labels
        self.head_kind = head_kind
        self.hidden_dim = hidden_dim
        self.dropout = dropout
        if head_kind == "linear":
            self.net: nn.Module = nn.Linear(input_dim, n_labels)
        elif head_kind == "mlp":
            self.net = nn.Sequential(
                nn.Linear(input_dim, hidden_dim),
                nn.LayerNorm(hidden_dim),
                nn.ReLU(),
                nn.Dropout(dropout),
                nn.Linear(hidden_dim, n_labels),
            )
        else:
            raise ValueError(f"head_kind inválido: {head_kind}")
        self._init_weights()

    def _init_weights(self) -> None:
        for module in self.modules():
            if isinstance(module, nn.Linear):
                nn.init.xavier_uniform_(module.weight)
                if module.bias is not None:
                    nn.init.zeros_(module.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if x.dim() == 1:
            x = x.unsqueeze(0)
        return self.net(x)


def compute_pos_weight(Y: np.ndarray, maximo: float = 30.0) -> np.ndarray:
    """sqrt(neg/pos) por classe — mesmo espírito da EmotionNeuralNetwork TF-IDF."""
    pos = Y.sum(axis=0).astype(np.float64)
    neg = Y.shape[0] - pos
    w = np.sqrt(neg / np.maximum(pos, 1.0))
    return np.clip(w, 1.0, maximo).astype(np.float32)


def optimize_thresholds(Y_val: np.ndarray, P_val: np.ndarray) -> np.ndarray:
    limiares: list[float] = []
    for j in range(Y_val.shape[1]):
        p, r, t = precision_recall_curve(Y_val[:, j], P_val[:, j])
        f1 = 2.0 * p * r / np.maximum(p + r, 1e-12)
        if len(t) == 0:
            limiares.append(0.5)
            continue
        best_idx = int(np.argmax(f1[:-1]))
        limiares.append(float(t[best_idx]))
    return np.asarray(limiares, dtype=np.float64)


class EmotionSbertPipeline:
    """Encoder E5 congelado + cabeça Torch multirrótulo + políticas de decisão."""

    def __init__(
        self,
        embedder: SBERTEmbedder | None = None,
        head_kind: HeadKind = "mlp",
        hidden_dim: int = 128,
        dropout: float = 0.2,
        labels: list[str] | None = None,
        primary_policy: PrimaryPolicy = "max_prob_active",
        abstain_min_max_prob: float = 0.35,
        random_state: int = 42,
        device: str | None = None,
    ) -> None:
        self.labels = list(labels or EKMAN_LABELS)
        if self.labels != list(EKMAN_LABELS):
            raise ValueError(f"Ordem oficial exigida: {EKMAN_LABELS}")
        self.head_kind = head_kind
        self.hidden_dim = hidden_dim
        self.dropout = dropout
        self.primary_policy: PrimaryPolicy = primary_policy
        self.abstain_min_max_prob = float(abstain_min_max_prob)
        self.random_state = random_state
        self.device = device or "cpu"
        self.embedder = embedder or SBERTEmbedder(
            model_name=DEFAULT_MODEL,
            normalize_default=True,
            local_files_only=True,
            device=self.device,
        )
        self.head_: EmotionMultilabelHead | None = None
        self.thresholds_: np.ndarray = np.full(len(self.labels), 0.5, dtype=np.float64)
        self.pos_weight_: np.ndarray | None = None
        self.best_epoch_: int | None = None
        self.train_history_: list[dict[str, float]] = []

    @property
    def embedding_dim(self) -> int:
        return int(self.embedder.embedding_dim)

    def _ensure_head(self, input_dim: int) -> EmotionMultilabelHead:
        if self.head_ is None:
            torch.manual_seed(self.random_state)
            self.head_ = EmotionMultilabelHead(
                input_dim=input_dim,
                n_labels=len(self.labels),
                head_kind=self.head_kind,
                hidden_dim=self.hidden_dim,
                dropout=self.dropout,
            ).to(self.device)
        return self.head_

    def encode(self, texts: list[str]) -> np.ndarray:
        cleaned = [("" if t is None else str(t)) for t in texts]
        return self.embedder.transform(cleaned, normalize=True)

    def predict_logits(self, X: np.ndarray) -> np.ndarray:
        assert self.head_ is not None
        self.head_.eval()
        with torch.no_grad():
            t = torch.tensor(X, dtype=torch.float32, device=self.device)
            logits = self.head_(t)
            return logits.detach().cpu().numpy()

    def predict_proba_from_embeddings(self, X: np.ndarray) -> np.ndarray:
        logits = self.predict_logits(X)
        return 1.0 / (1.0 + np.exp(-np.clip(logits, -50, 50)))

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        return self.predict_proba_from_embeddings(self.encode(texts))

    def predict_multilabel(self, texts: list[str]) -> list[list[str]]:
        probs = self.predict_proba(texts)
        out: list[list[str]] = []
        for p in probs:
            out.append(
                [self.labels[j] for j in range(len(self.labels)) if p[j] >= self.thresholds_[j]]
            )
        return out

    def decide_primary(self, probabilities: np.ndarray) -> PrimaryDecision:
        """Decide primária + abstenção a partir de um vetor de 7 probabilidades."""
        P = np.asarray(probabilities, dtype=np.float64).reshape(-1)
        if P.shape[0] != len(self.labels):
            raise ValueError("Dimensão de probabilidade incompatível com EKMAN_LABELS")
        if not np.all(np.isfinite(P)):
            return PrimaryDecision(
                primary_emotion=None,
                confidence=0.0,
                relative_score=None,
                detected_emotions=[],
                probabilities={lab: 0.0 for lab in self.labels},
                thresholds={lab: float(self.thresholds_[j]) for j, lab in enumerate(self.labels)},
                abstained=True,
                abstention_reason="non_finite_probabilities",
                policy=self.primary_policy,
            )

        thresh = self.thresholds_
        active = [self.labels[j] for j in range(len(self.labels)) if P[j] >= thresh[j]]
        prob_dict = {lab: float(round(P[j], 4)) for j, lab in enumerate(self.labels)}
        thresh_dict = {lab: float(round(thresh[j], 4)) for j, lab in enumerate(self.labels)}
        rel = P / np.maximum(thresh, 1e-6)

        abstained = False
        reason: str | None = None
        primary: str | None
        confidence: float
        relative_score: float | None = None

        if self.primary_policy == "max_prob":
            top = int(np.argmax(P))
            primary = self.labels[top]
            confidence = float(P[top])
            if confidence < self.abstain_min_max_prob and not active:
                abstained = True
                reason = "max_prob_below_floor_and_no_active"
                primary = None
        elif self.primary_policy == "max_prob_active":
            if not active:
                abstained = True
                reason = "no_label_above_threshold"
                primary = None
                confidence = float(np.max(P))
            else:
                idxs = [self.labels.index(a) for a in active]
                # Desempate clínico entre ativos quase empatados (<0.05 em P).
                best = max(idxs, key=lambda j: (P[j], -CLINICAL_PRIORITY.index(self.labels[j])))
                top_p = P[best]
                for clinical in CLINICAL_PRIORITY:
                    cj = self.labels.index(clinical)
                    if cj in idxs and (top_p - P[cj]) < 0.05 and P[cj] >= thresh[cj]:
                        best = cj
                        break
                primary = self.labels[best]
                confidence = float(P[best])
        elif self.primary_policy == "relative_threshold":
            if not active:
                abstained = True
                reason = "no_label_above_threshold"
                primary = None
                confidence = float(np.max(P))
            else:
                ranking = np.argsort(-rel)
                top_idx = int(ranking[0])
                primary = self.labels[top_idx]
                for clinical in CLINICAL_PRIORITY:
                    cj = self.labels.index(clinical)
                    if rel[cj] >= 1.0 and (rel[top_idx] - rel[cj]) < 0.15:
                        primary = clinical
                        top_idx = cj
                        break
                confidence = float(P[top_idx])
                relative_score = float(rel[top_idx])
        else:
            raise ValueError(f"primary_policy desconhecida: {self.primary_policy}")

        if (
            not abstained
            and primary is not None
            and confidence < self.abstain_min_max_prob
            and self.primary_policy != "max_prob"
        ):
            # shortcut: floor extra só para políticas abstentivas; upgrade se calibração melhorar
            if not active:
                abstained = True
                reason = "confidence_below_floor"
                primary = None

        return PrimaryDecision(
            primary_emotion=primary,
            confidence=float(round(confidence, 4)),
            relative_score=None if relative_score is None else float(round(relative_score, 4)),
            detected_emotions=active,
            probabilities=prob_dict,
            thresholds=thresh_dict,
            abstained=abstained,
            abstention_reason=reason,
            policy=self.primary_policy,
        )

    def predict_primary_emotion(self, text: str) -> dict[str, Any]:
        P = self.predict_proba([text])[0]
        decision = self.decide_primary(P)
        payload = asdict(decision)
        # Compatível com EmotionPipeline: campos usados por consumidores futuros.
        payload["is_abstention"] = decision.abstained
        return payload

    def fit_from_embeddings(
        self,
        X_train: np.ndarray,
        Y_train: np.ndarray,
        X_val: np.ndarray,
        Y_val: np.ndarray,
        *,
        epochs: int = 25,
        lr: float = 1e-3,
        weight_decay: float = 1e-4,
        batch_size: int = 128,
        patience: int = 5,
        use_pos_weight: bool = True,
    ) -> EmotionSbertPipeline:
        if X_train.shape[1] != 384:
            raise ValueError(f"Esperado embedding 384-D; recebido {X_train.shape[1]}")
        if Y_train.shape[1] != len(self.labels):
            raise ValueError("Y deve ter 7 colunas na ordem EKMAN_LABELS")

        torch.manual_seed(self.random_state)
        np.random.seed(self.random_state)

        head = self._ensure_head(X_train.shape[1])
        self.pos_weight_ = compute_pos_weight(Y_train) if use_pos_weight else np.ones(len(self.labels), dtype=np.float32)
        criterion = nn.BCEWithLogitsLoss(
            pos_weight=torch.tensor(self.pos_weight_, dtype=torch.float32, device=self.device)
        )
        optimizer = torch.optim.AdamW(head.parameters(), lr=lr, weight_decay=weight_decay)

        x_tr = torch.tensor(X_train, dtype=torch.float32)
        y_tr = torch.tensor(Y_train, dtype=torch.float32)
        dataset = torch.utils.data.TensorDataset(x_tr, y_tr)
        loader = torch.utils.data.DataLoader(
            dataset,
            batch_size=batch_size,
            shuffle=True,
            generator=torch.Generator().manual_seed(self.random_state),
        )

        best_score = -1.0
        best_state: dict[str, Any] | None = None
        best_epoch = 0
        stalled = 0
        self.train_history_ = []

        for epoch in range(1, epochs + 1):
            head.train()
            losses: list[float] = []
            for xb, yb in loader:
                xb = xb.to(self.device)
                yb = yb.to(self.device)
                optimizer.zero_grad(set_to_none=True)
                logits = head(xb)
                loss = criterion(logits, yb)
                loss.backward()
                optimizer.step()
                losses.append(float(loss.item()))

            P_val = self.predict_proba_from_embeddings(X_val)
            Yhat = (P_val >= 0.5).astype(int)
            f1_macro = float(f1_score(Y_val, Yhat, average="macro", zero_division=0))
            mean_loss = float(np.mean(losses)) if losses else 0.0
            self.train_history_.append(
                {"epoch": epoch, "train_loss": round(mean_loss, 6), "val_f1_macro@0.5": round(f1_macro, 6)}
            )
            logger.info(
                "Época %2d/%2d - loss=%.4f - val F1-macro@0.5=%.4f",
                epoch,
                epochs,
                mean_loss,
                f1_macro,
            )
            if f1_macro > best_score:
                best_score = f1_macro
                best_state = {k: v.detach().cpu().clone() for k, v in head.state_dict().items()}
                best_epoch = epoch
                stalled = 0
            else:
                stalled += 1
                if stalled >= patience:
                    logger.info("Early stopping na época %d (melhor=%d)", epoch, best_epoch)
                    break

        assert best_state is not None
        head.load_state_dict(best_state)
        self.best_epoch_ = best_epoch
        P_val = self.predict_proba_from_embeddings(X_val)
        self.thresholds_ = optimize_thresholds(Y_val, P_val)
        for lab, th in zip(self.labels, self.thresholds_):
            logger.info("Limiar [%-8s]: %.4f", lab, th)
        return self

    def fit(
        self,
        texts_train: list[str],
        Y_train: np.ndarray,
        texts_val: list[str],
        Y_val: np.ndarray,
        **kwargs: Any,
    ) -> EmotionSbertPipeline:
        self.embedder.fit(texts_train)
        X_train = self.encode(texts_train)
        X_val = self.encode(texts_val)
        return self.fit_from_embeddings(X_train, Y_train, X_val, Y_val, **kwargs)

    def save(self, output_dir: Path | str) -> Path:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        assert self.head_ is not None
        torch.save(
            {
                "state_dict": self.head_.state_dict(),
                "head_kind": self.head_kind,
                "hidden_dim": self.hidden_dim,
                "dropout": self.dropout,
                "input_dim": self.head_.input_dim,
                "n_labels": self.head_.n_labels,
            },
            out / ARTIFACT_MODEL,
        )
        meta = {
            "labels": self.labels,
            "primary_policy": self.primary_policy,
            "abstain_min_max_prob": self.abstain_min_max_prob,
            "random_state": self.random_state,
            "pos_weight_": self.pos_weight_,
            "best_epoch_": self.best_epoch_,
            "train_history_": self.train_history_,
            "embedder_params": self.embedder.get_params(),
            "thresholds_": self.thresholds_,
            "head_kind": self.head_kind,
            "hidden_dim": self.hidden_dim,
            "dropout": self.dropout,
        }
        joblib.dump(meta, out / ARTIFACT_META)
        (out / ARTIFACT_THRESHOLDS).write_text(
            json.dumps(
                {lab: float(self.thresholds_[i]) for i, lab in enumerate(self.labels)},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        # Embedder config only (pesos SBERT ficam no cache HF).
        joblib.dump(self.embedder, out / "embedder.joblib")
        return out

    @classmethod
    def load(cls, output_dir: Path | str, device: str | None = None) -> EmotionSbertPipeline:
        out = Path(output_dir)
        meta = joblib.load(out / ARTIFACT_META)
        embedder = joblib.load(out / "embedder.joblib")
        if isinstance(embedder, SBERTEmbedder):
            embedder.local_files_only = True
        pipe = cls(
            embedder=embedder,
            head_kind=meta["head_kind"],
            hidden_dim=meta["hidden_dim"],
            dropout=meta["dropout"],
            labels=meta["labels"],
            primary_policy=meta["primary_policy"],
            abstain_min_max_prob=meta["abstain_min_max_prob"],
            random_state=meta["random_state"],
            device=device or "cpu",
        )
        blob = torch.load(out / ARTIFACT_MODEL, map_location=pipe.device, weights_only=False)
        head = pipe._ensure_head(int(blob["input_dim"]))
        head.load_state_dict(blob["state_dict"])
        head.eval()
        pipe.thresholds_ = np.asarray(meta["thresholds_"], dtype=np.float64)
        pipe.pos_weight_ = meta.get("pos_weight_")
        pipe.best_epoch_ = meta.get("best_epoch_")
        pipe.train_history_ = meta.get("train_history_") or []
        return pipe
