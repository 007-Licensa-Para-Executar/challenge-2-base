"""Orquestração de produção contínua (Continuous Training, Drift Check e Serving Check)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from mlops.config import MLOpsConfig
from mlops.data import load_dataset
from mlops.monitoring import check_drift
from mlops.pipeline import run_mlops_pipeline
from mlops.registry import load_champion_model
from mlops.tracker import MLOpsTracker


def _load_reference_profile(tracker: MLOpsTracker, run_id: str) -> dict[str, Any] | None:
    """Baixa o artefato reference_profile.json de uma run do MLflow."""
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            local_path = tracker.client.download_artifacts(
                run_id,
                "reference_profile.json",
                dst_path=tmp_dir,
            )
            return json.loads(Path(local_path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def run_continuous_cycle(
    config: MLOpsConfig,
    recent_texts: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Executa o ciclo contínuo: detecta necessidade de retreinamento, treina e valida serving."""
    tracker = MLOpsTracker(
        tracking_uri=config.tracking_uri,
        experiment_name=config.experiment_name,
    )
    champion_before = tracker.get_champion_info(config.model_name, alias=config.promote_alias)
    _, _, current_dataset_hash = load_dataset(split=config.split)

    trigger_reasons: list[str] = []
    drift_report: dict[str, Any] | None = None

    if champion_before is None:
        trigger_reasons.append("no_champion")
    elif champion_before.get("dataset_hash") != current_dataset_hash:
        trigger_reasons.append("dataset_changed")

    if recent_texts and champion_before is not None:
        ref_profile = _load_reference_profile(tracker, champion_before["run_id"])
        if ref_profile is not None:
            loaded = load_champion_model(
                model_name=config.model_name,
                tracking_uri=config.tracking_uri,
                alias=config.promote_alias,
            )
            drift_report = check_drift(
                ref_profile,
                recent_texts,
                pipeline=loaded.pipeline,
                oov_threshold=config.drift_oov_threshold,
                low_conf_threshold=config.drift_low_conf_threshold,
                low_confidence_cutoff=config.low_confidence_cutoff,
            )
            if drift_report["drift_detected"]:
                trigger_reasons.append("drift_detected")

    if force and "forced" not in trigger_reasons:
        trigger_reasons.append("forced")

    retrained = bool(trigger_reasons)
    pipeline_result = run_mlops_pipeline(config) if retrained else None

    champion_after = tracker.get_champion_info(config.model_name, alias=config.promote_alias)
    serving_ready = False
    smoke_prediction: list[str] | None = None
    if champion_after is not None:
        loaded_champion = load_champion_model(
            model_name=config.model_name,
            tracking_uri=config.tracking_uri,
            alias=config.promote_alias,
        )
        smoke_prediction = loaded_champion.predict(["Hoje me senti tranquilo após conversar."])
        serving_ready = bool(smoke_prediction)

    return {
        "status": "ok",
        "retrained": retrained,
        "trigger_reasons": trigger_reasons,
        "drift_report": drift_report,
        "pipeline_result": pipeline_result,
        "champion": champion_after,
        "serving_ready": serving_ready,
        "smoke_prediction": smoke_prediction,
    }
