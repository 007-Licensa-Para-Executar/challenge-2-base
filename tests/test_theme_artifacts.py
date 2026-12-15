"""Testes da seleção de artefatos temáticos (v1 vs theme-v2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from models.theme_artifacts import (
    check_theme_classes_file,
    label_for_dir,
    resolve_theme_artifact_paths,
    validate_theme_artifacts,
)


def test_default_resolves_to_v1(tmp_path: Path):
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "best_theme_mlp.pt").write_bytes(b"x")
    (tmp_path / "dist" / "theme_embedder.joblib").write_bytes(b"y")
    paths = resolve_theme_artifact_paths(root=tmp_path, env={})
    assert paths.selected == "v1"
    assert paths.configured_explicitly is False
    assert paths.allows_legacy_vectorizer is True
    assert validate_theme_artifacts(paths) == paths.embedder_path


def test_profile_v2_balanced_no_fallback_to_v1(tmp_path: Path):
    dist = tmp_path / "dist"
    v2 = dist / "theme-v2" / "balanced"
    dist.mkdir()
    v2.mkdir(parents=True)
    # v1 presente, v2 incompleta
    (dist / "best_theme_mlp.pt").write_bytes(b"v1")
    (dist / "theme_embedder.joblib").write_bytes(b"v1e")
    (v2 / "best_theme_mlp.pt").write_bytes(b"v2")
    paths = resolve_theme_artifact_paths(
        root=tmp_path, env={"THEME_MODEL_PROFILE": "v2_balanced"}
    )
    assert paths.selected == "theme-v2-balanced"
    assert paths.configured_explicitly is True
    assert paths.allows_legacy_vectorizer is False
    with pytest.raises(FileNotFoundError, match="Não há fallback automático"):
        validate_theme_artifacts(paths)


def test_theme_model_dir_balanced_ok(tmp_path: Path):
    v2 = tmp_path / "dist" / "theme-v2" / "balanced"
    v2.mkdir(parents=True)
    (v2 / "best_theme_mlp.pt").write_bytes(b"w")
    (v2 / "theme_embedder.joblib").write_bytes(b"e")
    (v2 / "theme_classes.json").write_text(
        json.dumps(
            ["autopercepcao", "vinculos", "desempenho", "fisico", "rupturas", "outros"]
        ),
        encoding="utf-8",
    )
    paths = resolve_theme_artifact_paths(
        root=tmp_path, env={"THEME_MODEL_DIR": "dist/theme-v2/balanced"}
    )
    assert paths.selected == "theme-v2-balanced"
    assert validate_theme_artifacts(paths) == paths.embedder_path
    assert check_theme_classes_file(paths) is True


def test_invalid_profile():
    with pytest.raises(ValueError, match="THEME_MODEL_PROFILE"):
        resolve_theme_artifact_paths(env={"THEME_MODEL_PROFILE": "nope"})


def test_label_for_known_dirs(tmp_path: Path):
    assert label_for_dir(tmp_path / "dist", tmp_path) == "v1"
    assert label_for_dir(tmp_path / "dist/theme-v2/balanced", tmp_path) == "theme-v2-balanced"


def test_dashboard_cli_uses_env_dir(monkeypatch, tmp_path: Path):
    import agents.extractor.dashboard_cli as cli
    from models.theme_artifacts import resolve_theme_artifact_paths, validate_theme_artifacts

    v2 = tmp_path / "dist" / "theme-v2" / "balanced"
    v2.mkdir(parents=True)
    # Não carrega torch de verdade: só valida resolução usada pelo CLI.
    (v2 / "best_theme_mlp.pt").write_bytes(b"w")
    (v2 / "theme_embedder.joblib").write_bytes(b"e")
    monkeypatch.setenv("THEME_MODEL_DIR", str(v2))
    cli._reset_theme_predictor_cache()
    paths = resolve_theme_artifact_paths(root=tmp_path, env={"THEME_MODEL_DIR": str(v2)})
    assert paths.selected == "theme-v2-balanced"
    assert validate_theme_artifacts(paths).name == "theme_embedder.joblib"
    monkeypatch.delenv("THEME_MODEL_DIR", raising=False)
    cli._reset_theme_predictor_cache()
