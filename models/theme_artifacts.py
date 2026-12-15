"""Resolução explícita dos artefatos do classificador temático.

Variáveis de ambiente (relativas à raiz do repositório ou absolutas):

- ``THEME_MODEL_DIR``: diretório com ``best_theme_mlp.pt`` e ``theme_embedder.joblib``.
  Padrão: ``dist`` (checkpoint v1). Ex.: ``dist/theme-v2/balanced``.
- ``THEME_MODEL_PROFILE`` (opcional): atalho ``v1`` | ``v2_balanced`` | ``v2_none``
  usado somente se ``THEME_MODEL_DIR`` estiver vazio.

Não há fallback silencioso de um perfil configurado (ex.: v2) para ``dist/`` (v1).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

THEME_WEIGHTS_NAME = "best_theme_mlp.pt"
THEME_EMBEDDER_NAME = "theme_embedder.joblib"
LEGACY_VECTORIZER_NAME = "tfidf_vectorizer.joblib"
THEME_CLASSES_NAME = "theme_classes.json"

DEFAULT_DIR = "dist"
PROFILE_DIRS: dict[str, str] = {
    "v1": "dist",
    "theme-v1": "dist",
    "v2_balanced": "dist/theme-v2/balanced",
    "theme-v2-balanced": "dist/theme-v2/balanced",
    "v2_none": "dist/theme-v2/none",
    "theme-v2-none": "dist/theme-v2/none",
}
DIR_LABELS: dict[str, str] = {
    "dist": "v1",
    "dist/theme-v2/balanced": "theme-v2-balanced",
    "dist/theme-v2/none": "theme-v2-none",
}


@dataclass(frozen=True)
class ThemeArtifactPaths:
    """Caminhos resolvidos e metadados públicos (sem segredos)."""

    root: Path
    model_dir: Path
    model_path: Path
    embedder_path: Path
    legacy_vectorizer_path: Path
    classes_path: Path
    selected: str
    configured_explicitly: bool
    allows_legacy_vectorizer: bool

    def public_status(self, *, ready: bool | None = None, compatible: bool | None = None) -> dict[str, object]:
        status: dict[str, object] = {
            "selected": self.selected,
            "configuredExplicitly": self.configured_explicitly,
        }
        if ready is not None:
            status["ready"] = ready
        if compatible is not None:
            status["compatible"] = compatible
        return status


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _normalize_rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def label_for_dir(model_dir: Path, root: Path | None = None) -> str:
    root = root or repo_root()
    rel = _normalize_rel(model_dir, root)
    if rel in DIR_LABELS:
        return DIR_LABELS[rel]
    # Aceita caminhos absolutos que terminam nos diretórios conhecidos.
    for known, label in DIR_LABELS.items():
        if rel.endswith(known) or rel.rstrip("/").endswith(known):
            return label
    return "custom"


def resolve_theme_model_dir(
    *,
    root: Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[Path, str, bool]:
    """Retorna (model_dir, selected_label, configured_explicitly)."""
    root = root or repo_root()
    environ = env if env is not None else os.environ
    raw_dir = (environ.get("THEME_MODEL_DIR") or "").strip()
    raw_profile = (environ.get("THEME_MODEL_PROFILE") or "").strip().lower()
    configured = bool(raw_dir or raw_profile)

    if raw_dir:
        candidate = Path(raw_dir)
        model_dir = candidate if candidate.is_absolute() else (root / candidate)
    elif raw_profile:
        if raw_profile not in PROFILE_DIRS:
            known = ", ".join(sorted(PROFILE_DIRS))
            raise ValueError(
                f"THEME_MODEL_PROFILE inválido: {raw_profile!r}. Use um de: {known}."
            )
        model_dir = root / PROFILE_DIRS[raw_profile]
    else:
        model_dir = root / DEFAULT_DIR

    model_dir = model_dir.resolve()
    return model_dir, label_for_dir(model_dir, root), configured


def resolve_theme_artifact_paths(
    *,
    root: Path | None = None,
    env: dict[str, str] | None = None,
) -> ThemeArtifactPaths:
    root = (root or repo_root()).resolve()
    model_dir, selected, configured = resolve_theme_model_dir(root=root, env=env)
    # Legacy TF-IDF só no diretório padrão v1; perfis explícitos exigem embedder SBERT.
    allows_legacy = (not configured) and _normalize_rel(model_dir, root) == DEFAULT_DIR
    return ThemeArtifactPaths(
        root=root,
        model_dir=model_dir,
        model_path=model_dir / THEME_WEIGHTS_NAME,
        embedder_path=model_dir / THEME_EMBEDDER_NAME,
        legacy_vectorizer_path=model_dir / LEGACY_VECTORIZER_NAME,
        classes_path=model_dir / THEME_CLASSES_NAME,
        selected=selected,
        configured_explicitly=configured,
        allows_legacy_vectorizer=allows_legacy,
    )


def validate_theme_artifacts(paths: ThemeArtifactPaths) -> Path:
    """Garante pesos + embedder. Retorna o caminho do embedder/vetorizador a usar.

    Se o diretório foi escolhido explicitamente (ex.: theme-v2), a ausência de
    artefatos gera erro — sem cair silenciosamente em ``dist/`` (v1).
    """
    if not paths.model_path.is_file():
        raise FileNotFoundError(
            f"Artefato temático ausente para '{paths.selected}': {THEME_WEIGHTS_NAME}. "
            "Verifique THEME_MODEL_DIR / THEME_MODEL_PROFILE."
        )

    if paths.embedder_path.is_file():
        return paths.embedder_path

    if paths.allows_legacy_vectorizer and paths.legacy_vectorizer_path.is_file():
        return paths.legacy_vectorizer_path

    raise FileNotFoundError(
        f"Artefato temático ausente para '{paths.selected}': {THEME_EMBEDDER_NAME}. "
        "Verifique THEME_MODEL_DIR / THEME_MODEL_PROFILE. "
        "Não há fallback automático para o checkpoint v1."
    )


def check_theme_classes_file(paths: ThemeArtifactPaths) -> bool | None:
    """True/False se theme_classes.json existir; None se ausente."""
    if not paths.classes_path.is_file():
        return None
    try:
        raw = json.loads(paths.classes_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(raw, list):
        return False
    expected = {
        "autopercepcao",
        "vinculos",
        "desempenho",
        "fisico",
        "rupturas",
        "outros",
    }
    return set(raw) == expected and len(raw) == 6
