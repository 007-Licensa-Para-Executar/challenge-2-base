"""Inferenciador emocional para relatos de diários de pacientes.

Utiliza a rede neural treinada (GoEmotions PT-BR) e a taxonomia inspirada no filme
Divertidamente (Inside Out) e na plataforma How We Feel para extrair a emoção
predominante, suas cores associadas e o sub-sentimento mais granular com seu símbolo.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from agents.patient_diary.contracts import EmotionCheckin

import numpy as np

from agents.extractor.sentiment import analyze_polarity
from models.emotion_net import EKMAN_LABELS, EmotionPipeline
from models.emotion_taxonomy import (
    NEUTRO_DEF,
    SubEmotion,
    get_divertidamente_emotion,
    resolve_sub_emotion_with_source,
    strip_accents_text,
)

EMOTION_PROVENANCE_SCHEMA_VERSION = 1
RULE_HOSTILITY = "R1_hostility"
RULE_HOSTILITY_VARIANT_REVISED = "r1_v1_revised"
RULE_POSITIVE_POLARITY_VETO = "R2_positive_polarity_veto"
RULE_GRIEF = "R3_grief"
RULE_GRIEF_VARIANT_REVISED = "r3_v1_revised"
RULE_DISGUST = "R4_disgust"
RULE_DISGUST_VARIANT_REVISED = "r4_v1_revised"
RULE_ASSESSMENT_ANXIETY = "R5_assessment_anxiety"
RULE_ASSESSMENT_ANXIETY_VARIANT_REVISED = "r5_v1_revised"
RULE_DEJECTION = "R6_dejection"
RULE_NEGATIVE_POLARITY_VETO = "R7_negative_polarity_veto"

# Experimental rule revisions (opt-in). Default keeps original matchers.
_REVISION_ENABLED = frozenset({"revised", "v1", "experimental", "1", "true", "yes", "on"})
_REVISION_ORIGINAL = frozenset({"", "original", "orig", "default", "off", "false", "0", "no"})
# Joint heuristic profile (opt-in). Independent of EMOTION_MODEL_PROFILE.
_HEURISTIC_PROFILE_DEFAULT = frozenset({"", "default", "flags", "none"})
_HEURISTIC_PROFILE_ORIGINAL = frozenset({"original", "orig"})
_HEURISTIC_PROFILE_R134 = frozenset({"revised_r134", "r134", "revised-r134"})


def resolve_r1_revision(value: str | None = None) -> str:
    """Return ``original`` (default) or ``revised`` for the experimental R1 path."""
    raw = (value if value is not None else os.environ.get("EMOTION_R1_REVISION", "")).strip().lower()
    if raw in _REVISION_ENABLED:
        return "revised"
    return "original"


def resolve_r3_revision(value: str | None = None) -> str:
    """Return ``original`` (default) or ``revised`` for the experimental R3 path."""
    raw = (value if value is not None else os.environ.get("EMOTION_R3_REVISION", "")).strip().lower()
    if raw in _REVISION_ENABLED:
        return "revised"
    return "original"


def resolve_r4_revision(value: str | None = None) -> str:
    """Return ``original`` (default) or ``revised`` for the experimental R4 path."""
    raw = (value if value is not None else os.environ.get("EMOTION_R4_REVISION", "")).strip().lower()
    if raw in _REVISION_ENABLED:
        return "revised"
    return "original"


def resolve_r5_revision(value: str | None = None) -> str:
    """Return ``original`` (default) or ``revised`` for experimental R5.

    Independent of ``EMOTION_HEURISTIC_PROFILE`` / ``revised_r134``.
    Unknown values raise ``ValueError`` (no silent fallback).
    """
    raw = (value if value is not None else os.environ.get("EMOTION_R5_REVISION", "")).strip().lower()
    if raw in _REVISION_ORIGINAL:
        return "original"
    if raw in _REVISION_ENABLED:
        return "revised"
    raise ValueError(
        f"EMOTION_R5_REVISION inválido: {raw!r}. Use 'original', 'revised' ou deixe ausente."
    )


@dataclass(frozen=True)
class HeuristicRevisionConfig:
    """Effective R1/R3/R4 revision selection after profile + flag resolution.

    R5 is intentionally absent: controlled only by ``EMOTION_R5_REVISION``.
    """

    profile: str  # default | original | revised_r134
    r1: str
    r3: str
    r4: str

    def as_public_dict(self) -> dict[str, str]:
        return {
            "profile": self.profile,
            "r1": self.r1,
            "r3": self.r3,
            "r4": self.r4,
        }


def _normalize_heuristic_profile_name(raw: str) -> str | None:
    """Return canonical profile name, ``None`` for flag-only/default mode, or raise."""
    key = (raw or "").strip().lower()
    if key in _HEURISTIC_PROFILE_DEFAULT:
        return None
    if key in _HEURISTIC_PROFILE_ORIGINAL:
        return "original"
    if key in _HEURISTIC_PROFILE_R134:
        return "revised_r134"
    known = "original, revised_r134 (or empty/default for per-rule flags)"
    raise ValueError(f"EMOTION_HEURISTIC_PROFILE desconhecido: {raw!r}. Use um de: {known}.")


def _revision_from_raw(raw: str) -> str:
    key = (raw or "").strip().lower()
    if key in _REVISION_ENABLED:
        return "revised"
    return "original"


def resolve_heuristic_revisions(
    *,
    heuristic_profile: str | None = None,
    r1_revision: str | None = None,
    r3_revision: str | None = None,
    r4_revision: str | None = None,
    env: dict[str, str] | None = None,
) -> HeuristicRevisionConfig:
    """Resolve joint heuristic profile vs per-rule flags.

    Policy (no silent precedence):
    - No joint profile → individual ``EMOTION_R{1,3,4}_REVISION`` / ctor args as today.
    - Profile ``original`` → R1/R3/R4 original.
    - Profile ``revised_r134`` → R1/R3/R4 revised (R2/R5/R6/R7 unchanged).
    - If a profile is set and an individual flag/arg is explicitly set to a different
      revision, raise ``ValueError`` (contradiction).
    - Unknown profile → ``ValueError``.
    """
    environ = env if env is not None else os.environ
    if heuristic_profile is None:
        profile_raw = str(environ.get("EMOTION_HEURISTIC_PROFILE", "") or "")
    else:
        profile_raw = str(heuristic_profile)
    profile = _normalize_heuristic_profile_name(profile_raw)

    specs = (
        ("r1", r1_revision, "EMOTION_R1_REVISION", resolve_r1_revision),
        ("r3", r3_revision, "EMOTION_R3_REVISION", resolve_r3_revision),
        ("r4", r4_revision, "EMOTION_R4_REVISION", resolve_r4_revision),
    )
    resolved: dict[str, str] = {}
    explicit: dict[str, bool] = {}
    for name, kwarg, env_key, _resolver in specs:
        if kwarg is not None:
            raw = str(kwarg).strip().lower()
            explicit[name] = True
            resolved[name] = _revision_from_raw(raw)
        else:
            raw = str(environ.get(env_key, "") or "").strip().lower()
            explicit[name] = bool(raw)
            resolved[name] = _revision_from_raw(raw)

    if profile is None:
        return HeuristicRevisionConfig(
            profile="default",
            r1=resolved["r1"],
            r3=resolved["r3"],
            r4=resolved["r4"],
        )

    expected = "revised" if profile == "revised_r134" else "original"
    for name, _kwarg, env_key, _resolver in specs:
        if explicit[name] and resolved[name] != expected:
            source = env_key if _kwarg is None else f"{name}_revision"
            raise ValueError(
                f"Conflito heurístico: EMOTION_HEURISTIC_PROFILE={profile} exige "
                f"{name}={expected}, mas {source}={resolved[name]!r}."
            )
    return HeuristicRevisionConfig(
        profile=profile,
        r1=expected,
        r3=expected,
        r4=expected,
    )


def _match_triggers_with_spans(norm_text: str, triggers: tuple[str, ...]) -> list[dict[str, Any]]:
    """Registra apenas gatilhos presentes no texto normalizado, com offsets nesse texto."""
    matched: list[dict[str, Any]] = []
    for trig in triggers:
        start = norm_text.find(trig)
        if start < 0:
            continue
        matched.append(
            {
                "trigger": trig,
                "start": start,
                "end": start + len(trig),
                "basis": "normalized",
            }
        )
    return matched


def _word_boundary_spans(norm_text: str, trigger: str) -> list[tuple[int, int]]:
    """Find trigger occurrences with alphanumeric word boundaries (normalized text)."""
    if not trigger:
        return []
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(trigger)}(?![a-z0-9])")
    return [(m.start(), m.end()) for m in pattern.finditer(norm_text)]


def _clause_negated(norm_text: str, start: int, window: int = 48) -> bool:
    """True when a simple ``nao`` negation appears in the clause before ``start``."""
    left = norm_text[max(0, start - window) : start]
    for sep in (".", ";", "!", "?", ":", "\n"):
        if sep in left:
            left = left.rsplit(sep, 1)[-1]
    return bool(re.search(r"\bnao\b", left))


def _has_any_token(norm_text: str, tokens: tuple[str, ...]) -> bool:
    return any(_word_boundary_spans(norm_text, tok) for tok in tokens)


# Core aversion cues kept for the revised R4 (no bare desconforto / domestic dirt / lone nausea).
DISGUST_REVISED_CORE_TRIGGERS: tuple[str, ...] = (
    "asco",
    "asqueroso",
    "asquerosa",
    "hipocrita",
    "repulsa",
    "nojento",
    "nojenta",
    "vomitar",
    "podre",
    "estragado",
    "desprezo",
    "desdem",
    "imundo",
)
DISGUST_REVISED_AVERSION_CONTEXT: tuple[str, ...] = (
    "asco",
    "repulsa",
    "nojento",
    "nojenta",
    "nojo",
    "podre",
    "estragado",
    "vomitar",
    "imundo",
    "desprezo",
    "asqueroso",
    "asquerosa",
)
DISGUST_REVISED_PHYSICAL_NAUSEA_CONTEXT: tuple[str, ...] = (
    "remedio",
    "medicamento",
    "tratamento",
    "dose",
    "efeito",
    "enjoo",
    "estomago",
    "gastr",
    "pos operator",
    "posoperator",
)


def match_disgust_triggers_revised(norm_text: str) -> list[dict[str, Any]]:
    """Experimental R4 matcher: word boundaries, negation, and gated weak cues."""
    matched: list[dict[str, Any]] = []

    def _accept(trigger: str, start: int, end: int) -> None:
        if _clause_negated(norm_text, start):
            return
        matched.append(
            {
                "trigger": trigger,
                "start": start,
                "end": end,
                "basis": "normalized_word_boundary",
            }
        )

    for trig in DISGUST_REVISED_CORE_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            _accept(trig, start, end)

    # Náusea: only with aversion context and without clear medication/somatic framing.
    for start, end in _word_boundary_spans(norm_text, "nausea"):
        if _clause_negated(norm_text, start):
            continue
        if _has_any_token(norm_text, DISGUST_REVISED_PHYSICAL_NAUSEA_CONTEXT):
            continue
        if not _has_any_token(norm_text, DISGUST_REVISED_AVERSION_CONTEXT):
            continue
        _accept("nausea", start, end)

    # Sujeira/sujo: only when co-occurring with explicit aversion cues (not domestic chore).
    for trig in ("sujeira", "sujo"):
        for start, end in _word_boundary_spans(norm_text, trig):
            if _clause_negated(norm_text, start):
                continue
            if not _has_any_token(norm_text, DISGUST_REVISED_AVERSION_CONTEXT):
                continue
            _accept(trig, start, end)

    # Stable order by span start (deterministic provenance).
    matched.sort(key=lambda item: (item["start"], item["end"], item["trigger"]))
    return matched


# Unequivocal grief cues for revised R3 (word-boundary; negation handled in matcher).
GRIEF_REVISED_CORE_TRIGGERS: tuple[str, ...] = (
    "luto",
    "perda dolorosa",
    "falecimento",
    "saudade que doi",
    "chorei o dia todo",
    "chorando sem parar",
)
GRIEF_REVISED_PERSON_CONTEXT: tuple[str, ...] = (
    "mae",
    "pai",
    "mamae",
    "papai",
    "filho",
    "filha",
    "irmao",
    "irma",
    "tio",
    "tia",
    "avo",
    "marido",
    "esposa",
    "namorado",
    "namorada",
    "amigo",
    "amiga",
    "companheiro",
    "companheira",
    "bebe",
    "neto",
    "neta",
    "primo",
    "prima",
    "parente",
    "familiar",
    "alguem",
    "ninguem",
    "pessoa",
)
GRIEF_REVISED_NONAFFECTIVE_PERDI: tuple[str, ...] = (
    "emprego",
    "trabalho",
    "chave",
    "chaves",
    "onibus",
    "vaga",
    "bolsa",
    "fio",
    "carteira",
    "celular",
    "dinheiro",
    "prazo",
    "oportunidade",
    "jogo",
    "partida",
    "treino",
    "prova",
    "concurso",
    "senha",
    "documento",
    "passagem",
)
GRIEF_REVISED_DISTANT_DEATH: tuple[str, ...] = (
    "ator",
    "atriz",
    "cantor",
    "cantora",
    "celebridade",
    "famoso",
    "famosa",
    "noticia",
    "jornal",
    "site",
    "internet",
)
GRIEF_REVISED_THIRD_PARTY_MARKERS: tuple[str, ...] = (
    "disse que",
    "comentou que",
    "escreveu que",
    "no filme",
    "no livro",
    "o personagem",
    "a personagem",
)


def _window_has_token(norm_text: str, start: int, end: int, tokens: tuple[str, ...], radius: int = 40) -> bool:
    left = max(0, start - radius)
    right = min(len(norm_text), end + radius)
    chunk = norm_text[left:right]
    return any(_word_boundary_spans(chunk, tok) for tok in tokens)


def _looks_like_third_party_attribution(norm_text: str, start: int) -> bool:
    left = norm_text[max(0, start - 72) : start]
    return any(marker in left for marker in GRIEF_REVISED_THIRD_PARTY_MARKERS)


def match_grief_triggers_revised(norm_text: str) -> list[dict[str, Any]]:
    """Experimental R3 matcher: word boundaries, negation, and gated perdi/morreu."""
    matched: list[dict[str, Any]] = []

    def _accept(trigger: str, start: int, end: int) -> None:
        if _clause_negated(norm_text, start):
            return
        if _looks_like_third_party_attribution(norm_text, start):
            return
        matched.append(
            {
                "trigger": trigger,
                "start": start,
                "end": end,
                "basis": "normalized_word_boundary",
            }
        )

    for trig in GRIEF_REVISED_CORE_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            _accept(trig, start, end)

    # perdi: only affective/person loss; skip jobs, objects, figurative non-person losses.
    for start, end in _word_boundary_spans(norm_text, "perdi"):
        if _clause_negated(norm_text, start):
            continue
        if _looks_like_third_party_attribution(norm_text, start):
            continue
        if _window_has_token(norm_text, start, end, GRIEF_REVISED_NONAFFECTIVE_PERDI, radius=48):
            continue
        if not _window_has_token(norm_text, start, end, GRIEF_REVISED_PERSON_CONTEXT, radius=48):
            # Bare "perdi" without person/object cue stays inactive (avoids employment/object FPs).
            continue
        _accept("perdi", start, end)

    # morreu: personal/kinship grief; skip distant celebrity/news without personal link.
    for start, end in _word_boundary_spans(norm_text, "morreu"):
        if _clause_negated(norm_text, start):
            continue
        if _looks_like_third_party_attribution(norm_text, start):
            continue
        if _has_any_token(norm_text, GRIEF_REVISED_DISTANT_DEATH) and not _window_has_token(
            norm_text, start, end, GRIEF_REVISED_PERSON_CONTEXT, radius=56
        ):
            continue
        if not _window_has_token(norm_text, start, end, GRIEF_REVISED_PERSON_CONTEXT, radius=56):
            # Require a nearby person cue for death mentions.
            continue
        _accept("morreu", start, end)

    matched.sort(key=lambda item: (item["start"], item["end"], item["trigger"]))
    return matched


# Strong hostility/violence cues for revised R1 (normalized / unaccented forms).
HOSTILITY_REVISED_CORE_TRIGGERS: tuple[str, ...] = (
    "explodir",
    "explodi",
    "explodindo",
    "quebrar tudo",
    "matar",
    "esganar",
    "arrebentar",
    "estrangular",
    "destruir",
    "dar um soco",
    "dar na cara",
    "vontade de matar",
    "raiva mortal",
    "odio mortal",
    "quero explodir",
    "vou explodir",
    "bater nele",
    "bater nela",
    "raiva cega",
    "revolta",
    "revoltado",
    "revoltada",
    "indignado",
    "indignada",
    "indignacao",
    "furia",
    "furioso",
    "furiosa",
    "odio",
    "raiva",
    "irritacao",
    "irritado",
    "irritada",
)
# Hostility without the word "raiva" (narrow extras; not in original substring list).
HOSTILITY_REVISED_EXTRA_TRIGGERS: tuple[str, ...] = (
    "humilhar",
    "gritar com",
)
# Weak moral/judgment cues: only with interpersonal hostility context.
HOSTILITY_REVISED_WEAK_TRIGGERS: tuple[str, ...] = (
    "absurdo",
    "injustica",
    "desrespeito",
    "inaceitavel",
)
HOSTILITY_REVISED_INTERPERSONAL_CONTEXT: tuple[str, ...] = (
    "desprezo",
    "humilhar",
    "humilhante",
    "grosseria",
    "grosseiro",
    "discussao",
    "tratamento",
    "gestor",
    "equipe",
    "engolir",
    "insulto",
    "ofensa",
    "ofendeu",
    "gritar",
    "sala",
    "reuniao",
)
HOSTILITY_REVISED_TECHNICAL_RAIVA: tuple[str, ...] = (
    "motor",
    "motores",
    "torque",
    "equipamento",
    "hidraulico",
    "residual",
    "curva",
    "tecnico",
    "relatorio",
)
HOSTILITY_REVISED_THIRD_PARTY_MARKERS: tuple[str, ...] = (
    "disse que",
    "comentou que",
    "escreveu que",
    "sentiu raiva",
    "no filme",
    "o personagem",
    "a personagem",
)


def _looks_like_hostility_third_party(norm_text: str, start: int) -> bool:
    left = norm_text[max(0, start - 72) : start]
    return any(marker in left for marker in HOSTILITY_REVISED_THIRD_PARTY_MARKERS)


def match_hostility_triggers_revised(norm_text: str) -> list[dict[str, Any]]:
    """Experimental R1 matcher: word boundaries, negation, gated weak/technical cues."""
    matched: list[dict[str, Any]] = []

    def _accept(trigger: str, start: int, end: int) -> None:
        if _clause_negated(norm_text, start):
            return
        if _looks_like_hostility_third_party(norm_text, start):
            return
        matched.append(
            {
                "trigger": trigger,
                "start": start,
                "end": end,
                "basis": "normalized_word_boundary",
            }
        )

    for trig in HOSTILITY_REVISED_CORE_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            if trig == "raiva" and _has_any_token(norm_text, HOSTILITY_REVISED_TECHNICAL_RAIVA):
                continue
            _accept(trig, start, end)

    for trig in HOSTILITY_REVISED_EXTRA_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            _accept(trig, start, end)

    for trig in HOSTILITY_REVISED_WEAK_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            if not _has_any_token(norm_text, HOSTILITY_REVISED_INTERPERSONAL_CONTEXT):
                continue
            _accept(trig, start, end)

    matched.sort(key=lambda item: (item["start"], item["end"], item["trigger"]))
    return matched


def build_emotion_provenance(
    *,
    model_source: str,
    model_profile: str,
    raw_emotion: str,
    raw_confidence: float,
    final_emotion: str,
    final_confidence: float,
    heuristics_applied: bool,
    label_changed: bool,
    confidence_changed: bool,
    rule_id: str | None,
    triggers_matched: list[dict[str, Any]] | None,
    polarity_score_used: float | None,
    sub_emotion_id: str | None,
    sub_emotion_source: str,
    rule_variant: str | None = None,
    heuristic_profile: str | None = None,
    heuristic_revisions: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Contrato compacto de rastreabilidade (schema_version=1). Sem vetores/probabilidades."""
    heuristics: dict[str, Any] = {
        "applied": bool(heuristics_applied),
        "label_changed": bool(label_changed),
        "confidence_changed": bool(confidence_changed),
        "rule_id": rule_id,
        "triggers_matched": list(triggers_matched or []),
        "polarity_score_used": (
            None if polarity_score_used is None else round(float(polarity_score_used), 6)
        ),
    }
    if rule_variant:
        # Optional, backward-compatible field for experimental rule editions.
        heuristics["rule_variant"] = rule_variant
    payload: dict[str, Any] = {
        "schema_version": EMOTION_PROVENANCE_SCHEMA_VERSION,
        "model_source": model_source,
        "model_profile": model_profile,
        "raw": {
            "emotion": raw_emotion,
            "confidence": round(float(raw_confidence), 6),
        },
        "final": {
            "emotion": final_emotion,
            "confidence": round(float(final_confidence), 6),
        },
        "heuristics": heuristics,
        "sub_emotion": {
            "id": sub_emotion_id,
            "source": sub_emotion_source,
        },
    }
    # Optional joint-profile metadata (ignored by older readers).
    if heuristic_profile:
        payload["heuristic_profile"] = str(heuristic_profile)
    if heuristic_revisions:
        payload["heuristic_revisions"] = {
            "r1": str(heuristic_revisions.get("r1", "original")),
            "r3": str(heuristic_revisions.get("r3", "original")),
            "r4": str(heuristic_revisions.get("r4", "original")),
            "r5": str(heuristic_revisions.get("r5", "original")),
        }
    return payload

logger = logging.getLogger(__name__)

DEFAULT_EMOTION_MODEL_PATH = Path("dist/emotion_classifier.joblib")

# Gatilhos explícitos de hostilidade, violência, rompimento ou indignação (Raiva / Fúria 💥🔥)
HOSTILITY_TRIGGERS: tuple[str, ...] = (
    "explodir",
    "explodi",
    "explodindo",
    "quebrar tudo",
    "matar",
    "esganar",
    "arrebentar",
    "estrangular",
    "destruir",
    "dar um soco",
    "dar na cara",
    "vontade de matar",
    "raiva mortal",
    "odio mortal",
    "ódio mortal",
    "quero explodir",
    "vou explodir",
    "bater nele",
    "bater nela",
    "raiva cega",
    "injustica",
    "injustiça",
    "absurdo",
    "desrespeito",
    "inaceitavel",
    "inaceitável",
    "revolta",
    "revoltado",
    "revoltada",
    "indignado",
    "indignada",
    "indignacao",
    "indignação",
    "furia",
    "fúria",
    "furioso",
    "furiosa",
    "odio",
    "ódio",
    "raiva",
    "irritacao",
    "irritação",
    "irritado",
    "irritada",
)

# Gatilhos de aversão e desprezo somático ou moral (Nojinho / Aversão / Desprezo 🛡️🚫)
DISGUST_TRIGGERS: tuple[str, ...] = (
    "asco",
    "asqueroso",
    "asquerosa",
    "hipocrita",
    "hipócrita",
    "nausea",
    "náusea",
    "ânsia",
    "repulsa",
    "nojento",
    "nojenta",
    "vomitar",
    "podre",
    "estragado",
    "desprezo",
    "desdém",
    "desconforto",
    "desagradavel",
    "desagradável",
    "sujeira",
    "sujo",
    "imundo",
)

# Gatilhos de avaliação, cobrança e ansiedade antecipatória (Medo / Ansiedade 🌀)
ASSESSMENT_ANXIETY_TRIGGERS: tuple[str, ...] = (
    "prova",
    "provas",
    "exame",
    "exames",
    "teste",
    "testes",
    "concurso",
    "entrevista",
    "prazo",
    "cirurgia",
    "resultado de exame",
    "diagnostico",
    "diagnóstico",
    "vou ter prova",
    "ter prova",
    "dia de prova",
    "ansioso",
    "ansiosa",
    "ansiedade",
    "apavorado",
    "apavorada",
    "pânico",
    "panico",
    "crise de panico",
    "crise de pânico",
    "coracao disparou",
    "coração disparou",
    "coracao disparado",
    "coração disparado",
    "falta de ar",
    "insonia",
    "insônia",
    "angustia",
    "angústia",
    "inseguro",
    "insegura",
    "inseguranca",
    "insegurança",
)

# --- R5 revised (opt-in via EMOTION_R5_REVISION): word-boundary + gates ---
ASSESSMENT_REVISED_STRONG_TRIGGERS: tuple[str, ...] = (
    "ansioso",
    "ansiosa",
    "ansiedade",
    "apavorado",
    "apavorada",
    "panico",
    "crise de panico",
    "coracao disparou",
    "coracao disparado",
    "falta de ar",
    "angustia",
    "inseguro",
    "insegura",
    "inseguranca",
)
ASSESSMENT_REVISED_PHRASE_TRIGGERS: tuple[str, ...] = (
    "vou ter prova",
    "ter prova",
    "dia de prova",
    "resultado de exame",
)
ASSESSMENT_REVISED_GATED_NOUNS: tuple[str, ...] = (
    "prova",
    "provas",
    "exame",
    "exames",
    "teste",
    "testes",
    "concurso",
    "entrevista",
    "prazo",
    "cirurgia",
    "diagnostico",
    "avaliacao",
)
ASSESSMENT_REVISED_AFFECT_CUES: tuple[str, ...] = (
    "medo",
    "ansioso",
    "ansiosa",
    "ansiedade",
    "apavorado",
    "apavorada",
    "panico",
    "angustia",
    "inseguro",
    "insegura",
    "inseguranca",
    "nervoso",
    "nervosa",
    "temor",
    "receio",
    "preocupado",
    "preocupada",
    "preocupacao",
    "insonia",
    "falta de ar",
)
ASSESSMENT_REVISED_AFFECT_SUBSTRINGS: tuple[str, ...] = (
    "preocup",
    "coracao dispar",
    "nao consigo dormir",
    "nao dormi",
)
ASSESSMENT_REVISED_TECH_TEST_CONTEXT: tuple[str, ...] = (
    "usabilidade",
    "microfone",
    "aplicativo",
    "software",
    "codigo",
    "unitario",
    "automatizado",
    "fone",
    "carregador",
)
ASSESSMENT_REVISED_ROUTINE_EXAME_CONTEXT: tuple[str, ...] = (
    "sangue",
    "rotina",
    "agenda",
    "checkup",
    "check up",
    "prontuario",
)
ASSESSMENT_REVISED_COMPLETED_PROVA_CUES: tuple[str, ...] = (
    "ja acabou",
    "ja passou",
    "ja terminei",
    "ja fiz",
    "prova ja",
)
ASSESSMENT_REVISED_THIRD_PARTY_MARKERS: tuple[str, ...] = (
    "disse que",
    "comentou que",
    "escreveu que",
    "falou que",
    "no filme",
    "no livro",
    "o personagem",
    "a personagem",
)


def _assessment_third_party(norm_text: str, start: int) -> bool:
    left = norm_text[max(0, start - 72) : start]
    return any(marker in left for marker in ASSESSMENT_REVISED_THIRD_PARTY_MARKERS)


def _has_non_negated_assessment_affect(norm_text: str) -> bool:
    for tok in ASSESSMENT_REVISED_AFFECT_CUES:
        for start, _end in _word_boundary_spans(norm_text, tok):
            if _clause_negated(norm_text, start):
                continue
            if _assessment_third_party(norm_text, start):
                continue
            return True
    for frag in ASSESSMENT_REVISED_AFFECT_SUBSTRINGS:
        idx = norm_text.find(frag)
        if idx < 0:
            continue
        if _clause_negated(norm_text, idx):
            continue
        if _assessment_third_party(norm_text, idx):
            continue
        return True
    return False


def _has_assessment_noun(norm_text: str) -> bool:
    return any(_word_boundary_spans(norm_text, noun) for noun in ASSESSMENT_REVISED_GATED_NOUNS)


def match_assessment_anxiety_triggers_revised(norm_text: str) -> list[dict[str, Any]]:
    """Experimental R5 matcher: word boundaries, negation, citation, gated admin nouns."""
    matched: list[dict[str, Any]] = []
    affect_ok = _has_non_negated_assessment_affect(norm_text)

    def _accept(trigger: str, start: int, end: int) -> None:
        matched.append(
            {
                "trigger": trigger,
                "start": start,
                "end": end,
                "basis": "normalized_word_boundary",
            }
        )

    def _eligible(start: int) -> bool:
        if _clause_negated(norm_text, start):
            return False
        if _assessment_third_party(norm_text, start):
            return False
        return True

    for trig in ASSESSMENT_REVISED_STRONG_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            if _eligible(start):
                _accept(trig, start, end)

    # Insônia: only with an assessment noun (concurso/prova/…); alone is too broad.
    for start, end in _word_boundary_spans(norm_text, "insonia"):
        if not _eligible(start):
            continue
        if not _has_assessment_noun(norm_text):
            continue
        _accept("insonia", start, end)

    for trig in ASSESSMENT_REVISED_PHRASE_TRIGGERS:
        for start, end in _word_boundary_spans(norm_text, trig):
            if not _eligible(start):
                continue
            # "resultado de exame" sem afeto costuma ser administrativo.
            if trig == "resultado de exame" and not affect_ok:
                continue
            _accept(trig, start, end)

    for trig in ASSESSMENT_REVISED_GATED_NOUNS:
        for start, end in _word_boundary_spans(norm_text, trig):
            if not _eligible(start):
                continue
            if trig in ("teste", "testes") and _has_any_token(
                norm_text, ASSESSMENT_REVISED_TECH_TEST_CONTEXT
            ):
                continue
            if trig in ("exame", "exames") and _has_any_token(
                norm_text, ASSESSMENT_REVISED_ROUTINE_EXAME_CONTEXT
            ):
                if not affect_ok:
                    continue
            if trig in ("prova", "provas"):
                window = norm_text[max(0, start - 24) : min(len(norm_text), end + 40)]
                if any(cue in window for cue in ASSESSMENT_REVISED_COMPLETED_PROVA_CUES):
                    if not affect_ok:
                        continue
            if not affect_ok:
                continue
            _accept(trig, start, end)

    matched.sort(key=lambda item: (item["start"], item["end"], item["trigger"]))
    return matched


# Gatilhos de dejetividade, exaustão e desânimo profundo (Tristeza / Desânimo 🌧️)
DEJECTION_TRIGGERS: tuple[str, ...] = (
    "dia pessimo",
    "dia péssimo",
    "que dia pessimo",
    "que dia péssimo",
    "dia horrivel",
    "dia horrível",
    "dia ruim",
    "nada da certo",
    "nada dá certo",
    "vontade de desistir",
    "sem esperanca",
    "sem esperança",
    "sem forcas",
    "sem forças",
    "sem animo",
    "sem ânimo",
    "nao tenho animo",
    "não tenho ânimo",
    "sem energia",
    "passei o dia todo deitado",
    "deitado sem forcas",
    "deitado sem forças",
    "queria sumir",
    "vontade de sumir",
    "não aguento mais",
    "nao aguento mais",
    "desanimado",
    "desanimada",
    "desanimo",
    "desânimo",
    "sofrimento",
)

# Gatilhos de perda e luto agudo (Tristeza / Luto 💧)
GRIEF_TRIGGERS: tuple[str, ...] = (
    "luto",
    "perdi",
    "perda dolorosa",
    "morreu",
    "falecimento",
    "saudade que doi",
    "saudade que dói",
    "chorei o dia todo",
    "chorando sem parar",
)


@dataclass
class EmotionDiaryResult:
    """Resultado da análise emocional do diário de um paciente com Divertidamente e How We Feel."""

    primary_emotion: str
    confidence: float
    relative_score: float
    detected_emotions: list[str]
    probabilities: dict[str, float]
    thresholds: dict[str, float]
    is_risk_emotion: bool
    character: str = ""
    color_name: str = ""
    color_hex: str = ""
    color_secondary_hex: str = ""
    active_sub_emotion: SubEmotion | None = None
    all_sub_emotions: list[SubEmotion] = field(default_factory=list)
    ekman_emotion: str = ""
    score_semantics: str = "threshold_relative_ratio"
    # Origem do classificador principal (rede); sub-emoção Ollama é metadado do frontend.
    model_source: str = "unknown"  # contingency | baseline_tfidf | legacy_dist | injected
    model_profile: str = "default"
    raw_primary_emotion: str = ""
    raw_confidence: float = 0.0
    heuristics_applied: bool = False
    label_changed: bool = False
    confidence_changed: bool = False
    rule_id: str | None = None
    triggers_matched: list[dict[str, Any]] = field(default_factory=list)
    polarity_score_used: float | None = None
    sub_emotion_source: str = "default_primary"
    emotion_provenance: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.active_sub_emotion is not None:
            data["active_sub_emotion"] = self.active_sub_emotion.to_dict()
        data["all_sub_emotions"] = [
            s.to_dict() if hasattr(s, "to_dict") else s for s in self.all_sub_emotions
        ]
        return data

    def to_checkin(self, entry_id: str) -> EmotionCheckin:
        """Converte o resultado emocional no contrato EmotionCheckin do diário do paciente."""
        from agents.patient_diary.contracts import parse_emotion_checkin

        sub_name = self.active_sub_emotion.nome if self.active_sub_emotion else self.character
        sub_symbol = self.active_sub_emotion.simbolo if self.active_sub_emotion else "⚖️"
        clamped_conf = min(1.0, max(0.0, float(round(self.confidence, 4))))
        return parse_emotion_checkin(
            entry_id=entry_id,
            primary_emotion=self.primary_emotion.lower(),
            character=self.character,
            color_name=self.color_name,
            color_hex=self.color_hex,
            sub_emotion_name=sub_name,
            sub_emotion_symbol=sub_symbol,
            confidence=clamped_conf,
            is_risk_emotion=self.is_risk_emotion,
        )


class EmotionDiaryPredictor:
    """Preditor de emoções clínicas alimentado pela rede neural NumPy e taxonomia Divertidamente."""

    def __init__(
        self,
        model_path: Path | str = DEFAULT_EMOTION_MODEL_PATH,
        pipeline: EmotionPipeline | None = None,
        *,
        allow_contingency_fallback: bool = True,
        model_profile: str = "default",
        validate_pipeline: bool = False,
        r1_revision: str | None = None,
        r3_revision: str | None = None,
        r4_revision: str | None = None,
        r5_revision: str | None = None,
        heuristic_profile: str | None = None,
    ) -> None:
        self.model_path = Path(model_path)
        self.pipeline: EmotionPipeline | None = pipeline
        self.allow_contingency_fallback = allow_contingency_fallback
        self.model_profile = model_profile
        self.validate_pipeline = validate_pipeline
        # Independent of EMOTION_MODEL_PROFILE: toggles R1/R3/R4 matching / joint profile.
        cfg = resolve_heuristic_revisions(
            heuristic_profile=heuristic_profile,
            r1_revision=r1_revision,
            r3_revision=r3_revision,
            r4_revision=r4_revision,
        )
        self.heuristic_profile = cfg.profile
        self.r1_revision = cfg.r1
        self.r3_revision = cfg.r3
        self.r4_revision = cfg.r4
        # R5 opt-in is independent of revised_r134 / EMOTION_HEURISTIC_PROFILE.
        self.r5_revision = resolve_r5_revision(r5_revision)
        self.model_source: str = "injected" if pipeline is not None else "unknown"
        if self.pipeline is None:
            self._load()
        elif self.validate_pipeline:
            from models.emotion_artifacts import validate_emotion_pipeline

            validate_emotion_pipeline(self.pipeline, selected=self.model_profile)

    def _load(self) -> None:
        from models.emotion_artifacts import validate_emotion_pipeline

        if self.model_path.exists():
            try:
                loaded = EmotionPipeline.load(self.model_path)
                if self.validate_pipeline or not self.allow_contingency_fallback:
                    validate_emotion_pipeline(loaded, selected=self.model_profile)
                self.pipeline = loaded
                n_feat = int(getattr(loaded, "n_features", 0) or 0)
                if self.model_profile == "baseline-tfidf":
                    self.model_source = "baseline_tfidf"
                elif n_feat == 200:
                    self.model_source = "contingency"
                else:
                    self.model_source = "legacy_dist"
                logger.info(
                    "Modelo de emoções carregado (%s / %s) de %s",
                    self.model_source,
                    self.model_profile,
                    self.model_path,
                )
                return
            except (OSError, TypeError, ValueError, KeyError) as exc:
                if not self.allow_contingency_fallback:
                    raise RuntimeError(
                        f"Falha ao carregar artefato emocional '{self.model_profile}' "
                        f"em {self.model_path}: {exc}. "
                        "Sem fallback silencioso para a contingência."
                    ) from exc
                logger.error("Falha ao carregar modelo de emoções de %s: %s", self.model_path, exc)

        if not self.allow_contingency_fallback:
            raise FileNotFoundError(
                f"Artefato emocional ausente para '{self.model_profile}': {self.model_path}. "
                "Sem fallback silencioso para a contingência de 14 frases."
            )

        logger.info(
            "Arquivo do modelo não encontrado em %s. Inicializando pipeline de contingência...",
            self.model_path,
        )
        self.pipeline = self._create_fallback_pipeline()
        self.model_source = "contingency"

    @staticmethod
    def _create_fallback_pipeline() -> EmotionPipeline:
        """Cria um pipeline de contingência calibrado para testes e ambientes sem modelo pré-treinado."""
        seed_texts = [
            # medo
            "Estou em pânico e com muito medo dos resultados do exame, meu coração fica disparado e não consigo dormir",
            "Estou apavorado e com muito medo do diagnóstico e pânico",
            # tristeza
            "Hoje eu chorei o dia todo, sinto um aperto no peito, um luto imenso e um desespero que não passa",
            "Sinto uma tristeza profunda, luto e choro sem parar",
            # raiva
            "Senti uma fúria e um ódio gigantesco com o descaso dos médicos, que raiva desse hospital",
            "Que ódio e raiva dessa situação injusta e fúria",
            # nojo
            "Que nojo terrível daquela comida podre e estragada, fiquei com uma repulsa e náusea insuportável",
            "Que nojo dessa comida estragada e podre com repulsa e náusea",
            # surpresa
            "Que surpresa inacreditável e espanto ver isso acontecer",
            "Fiquei chocado de surpresa e espanto",
            # alegria
            "Hoje foi um dia maravilhoso, a medicação fez efeito, me sinto em paz, com esperança e muito feliz",
            "Estou muito feliz e radiante hoje com esperança e paz",
            # neutro
            "Fui até o posto de saúde, peguei os medicamentos da receita e voltei para casa às duas da tarde",
            "Peguei o ônibus e comprei o pão na rotina normal",
        ]
        y_seed = np.zeros((14, len(EKMAN_LABELS)), dtype=int)
        for i in range(len(EKMAN_LABELS)):
            y_seed[2 * i, i] = 1
            y_seed[2 * i + 1, i] = 1

        pipe = EmotionPipeline(n_features=200, hidden_units=[16], random_state=42)
        pipe.fit(
            texts_train=seed_texts,
            Y_train=y_seed,
            texts_val=seed_texts,
            Y_val=y_seed,
            epochs=10,
            lr=0.5,
            batch_size=2,
        )
        return pipe

    def is_ready(self) -> bool:
        return self.pipeline is not None

    def predict(self, diary_text: str | None) -> EmotionDiaryResult:
        """Extrai a emoção mais condizente com o relato do paciente e seus atributos visuais."""
        if not self.is_ready():
            raise RuntimeError(
                f"Modelo de emoções não carregado. Execute 'python -m models.train_emotion' para gerar {self.model_path}."
            )

        assert self.pipeline is not None
        clean_text = (diary_text or "").strip()
        if not clean_text:
            neutro_sub = NEUTRO_DEF.sub_sentimentos[0]
            provenance = build_emotion_provenance(
                model_source=self.model_source,
                model_profile=self.model_profile,
                raw_emotion="neutro",
                raw_confidence=1.0,
                final_emotion="neutro",
                final_confidence=1.0,
                heuristics_applied=False,
                label_changed=False,
                confidence_changed=False,
                rule_id=None,
                triggers_matched=[],
                polarity_score_used=None,
                sub_emotion_id=neutro_sub.id,
                sub_emotion_source="default_primary",
                heuristic_profile=self.heuristic_profile,
                heuristic_revisions={
                    "r1": self.r1_revision,
                    "r3": self.r3_revision,
                    "r4": self.r4_revision,
                    "r5": self.r5_revision,
                },
            )
            return EmotionDiaryResult(
                primary_emotion=NEUTRO_DEF.id,
                character=NEUTRO_DEF.personagem,
                color_name=NEUTRO_DEF.cor_nome,
                color_hex=NEUTRO_DEF.cor_hex,
                color_secondary_hex=NEUTRO_DEF.cor_secundaria_hex,
                active_sub_emotion=neutro_sub,
                all_sub_emotions=list(NEUTRO_DEF.sub_sentimentos),
                ekman_emotion="neutro",
                confidence=1.0,
                relative_score=1.0,
                detected_emotions=["neutro"],
                probabilities={lbl: (1.0 if lbl == "neutro" else 0.0) for lbl in EKMAN_LABELS},
                thresholds=dict(
                    zip(EKMAN_LABELS, self.pipeline.thresholds_.tolist(), strict=False)
                ),
                is_risk_emotion=False,
                model_source=self.model_source,
                model_profile=self.model_profile,
                raw_primary_emotion="neutro",
                raw_confidence=1.0,
                heuristics_applied=False,
                label_changed=False,
                confidence_changed=False,
                rule_id=None,
                triggers_matched=[],
                polarity_score_used=None,
                sub_emotion_source="default_primary",
                emotion_provenance=provenance,
            )

        res = self.pipeline.predict_primary_emotion(clean_text)
        raw_primary = res["primary_emotion"]
        raw_conf = float(res["confidence"])
        raw_rel = res["relative_score"]
        probs = res["probabilities"]
        thresholds = res["thresholds"]

        # Motor de Fusão e Guardrail Clínico (R1–R7: ordem e decisões preservadas)
        norm_text = strip_accents_text(clean_text)
        polarity_res = analyze_polarity(clean_text)
        pol_score = polarity_res.score

        effective_primary = raw_primary
        effective_conf = raw_conf
        effective_rel = raw_rel
        rule_id: str | None = None
        triggers_matched: list[dict[str, Any]] = []
        polarity_score_used: float | None = None

        if self.r1_revision == "revised":
            hostility_hits = match_hostility_triggers_revised(norm_text)
        else:
            hostility_hits = _match_triggers_with_spans(norm_text, HOSTILITY_TRIGGERS)
        if self.r3_revision == "revised":
            grief_hits = match_grief_triggers_revised(norm_text)
        else:
            grief_hits = _match_triggers_with_spans(norm_text, GRIEF_TRIGGERS)
        if self.r4_revision == "revised":
            disgust_hits = match_disgust_triggers_revised(norm_text)
        else:
            disgust_hits = _match_triggers_with_spans(norm_text, DISGUST_TRIGGERS)
        if self.r5_revision == "revised":
            anxiety_hits = match_assessment_anxiety_triggers_revised(norm_text)
        else:
            anxiety_hits = _match_triggers_with_spans(norm_text, ASSESSMENT_ANXIETY_TRIGGERS)
        dejection_hits = _match_triggers_with_spans(norm_text, DEJECTION_TRIGGERS)
        rule_variant: str | None = None

        # 1. Regra de Hostilidade e Agressão Explosiva / Indignação (Raiva / Fúria 💥🔥)
        if hostility_hits:
            effective_primary = "raiva"
            effective_conf = max(raw_conf, 0.88)
            effective_rel = max(raw_rel, 1.85)
            rule_id = RULE_HOSTILITY
            triggers_matched = hostility_hits
            if self.r1_revision == "revised":
                rule_variant = RULE_HOSTILITY_VARIANT_REVISED

        # 2. Veto Clínico por Polaridade Positiva (esperança, gratidão, melhora)
        elif (
            pol_score >= 0.15
            and effective_primary in ("tristeza", "raiva", "medo", "nojo", "neutro")
            and raw_conf < 0.82
        ):
            effective_primary = "alegria"
            effective_conf = max(raw_conf, 0.88)
            effective_rel = max(raw_rel, 1.8)
            rule_id = RULE_POSITIVE_POLARITY_VETO
            polarity_score_used = float(pol_score)

        # 3. Regra de Luto e Perda Aguda (Tristeza / Luto 💧)
        elif grief_hits:
            effective_primary = "tristeza"
            effective_conf = max(raw_conf, 0.90)
            effective_rel = max(raw_rel, 2.0)
            rule_id = RULE_GRIEF
            triggers_matched = grief_hits
            if self.r3_revision == "revised":
                rule_variant = RULE_GRIEF_VARIANT_REVISED

        # 4. Regra de Aversão e Desprezo Somático/Moral (Nojinho / Aversão / Desprezo 🛡️🚫)
        elif disgust_hits:
            effective_primary = "nojo"
            effective_conf = max(raw_conf, 0.85)
            effective_rel = max(raw_rel, 1.8)
            rule_id = RULE_DISGUST
            triggers_matched = disgust_hits
            if self.r4_revision == "revised":
                rule_variant = RULE_DISGUST_VARIANT_REVISED

        # 5. Regra de Ansiedade de Avaliação e Pânico Somático (Medo / Ansiedade / Pânico 🌀⚡)
        elif anxiety_hits:
            effective_primary = "medo"
            effective_conf = max(raw_conf, 0.88)
            effective_rel = max(raw_rel, 1.85)
            rule_id = RULE_ASSESSMENT_ANXIETY
            triggers_matched = anxiety_hits
            if self.r5_revision == "revised":
                rule_variant = RULE_ASSESSMENT_ANXIETY_VARIANT_REVISED

        # 6. Regra de Desânimo e Depressão (Tristeza / Desânimo 🌧️)
        elif dejection_hits:
            effective_primary = "tristeza"
            effective_conf = max(raw_conf, 0.88)
            effective_rel = max(raw_rel, 1.85)
            rule_id = RULE_DEJECTION
            triggers_matched = dejection_hits

        # 7. Veto Clínico por Polaridade Negativa
        # Se a frase é marcadamente negativa no léxico clínico (score <= -0.15)
        elif pol_score <= -0.15 and effective_primary in ("alegria", "surpresa", "neutro"):
            neg_candidates = ["tristeza", "medo", "raiva", "nojo"]
            neg_scores = {
                c: probs.get(c, 0.0) / max(thresholds.get(c, 0.5), 1e-6)
                for c in neg_candidates
            }
            best_neg = max(neg_scores, key=neg_scores.get)
            effective_primary = best_neg
            effective_conf = probs.get(best_neg, 0.75)
            effective_rel = neg_scores[best_neg]
            rule_id = RULE_NEGATIVE_POLARITY_VETO
            polarity_score_used = float(pol_score)

        profile = get_divertidamente_emotion(effective_primary)
        active_sub, sub_source = resolve_sub_emotion_with_source(profile.id, clean_text)

        label_changed = effective_primary != raw_primary
        confidence_changed = abs(float(effective_conf) - raw_conf) > 1e-12
        heuristics_applied = rule_id is not None
        provenance = build_emotion_provenance(
            model_source=self.model_source,
            model_profile=self.model_profile,
            raw_emotion=raw_primary,
            raw_confidence=raw_conf,
            final_emotion=effective_primary,
            final_confidence=float(effective_conf),
            heuristics_applied=heuristics_applied,
            label_changed=label_changed,
            confidence_changed=confidence_changed,
            rule_id=rule_id,
            triggers_matched=triggers_matched,
            polarity_score_used=polarity_score_used,
            sub_emotion_id=active_sub.id if active_sub else None,
            sub_emotion_source=sub_source,
            rule_variant=rule_variant,
            heuristic_profile=self.heuristic_profile,
            heuristic_revisions={
                "r1": self.r1_revision,
                "r3": self.r3_revision,
                "r4": self.r4_revision,
                "r5": self.r5_revision,
            },
        )

        return EmotionDiaryResult(
            primary_emotion=profile.id,
            character=profile.personagem,
            color_name=profile.cor_nome,
            color_hex=profile.cor_hex,
            color_secondary_hex=profile.cor_secundaria_hex,
            active_sub_emotion=active_sub,
            all_sub_emotions=list(profile.sub_sentimentos),
            ekman_emotion=effective_primary,
            confidence=effective_conf,
            relative_score=effective_rel,
            detected_emotions=res["detected_emotions"],
            probabilities=res["probabilities"],
            thresholds=res["thresholds"],
            is_risk_emotion=profile.is_risk_emotion,
            model_source=self.model_source,
            model_profile=self.model_profile,
            raw_primary_emotion=raw_primary,
            raw_confidence=raw_conf,
            heuristics_applied=heuristics_applied,
            label_changed=label_changed,
            confidence_changed=confidence_changed,
            rule_id=rule_id,
            triggers_matched=triggers_matched,
            polarity_score_used=polarity_score_used,
            sub_emotion_source=sub_source,
            emotion_provenance=provenance,
        )

    def analyze_entry(self, entry: Any, text: str | None = None) -> EmotionCheckin:
        """Processa um PatientEntry (ou similar) e retorna seu EmotionCheckin enriquecido."""
        raw_text = text if text is not None else getattr(entry, "original_text", "")
        result = self.predict(raw_text)
        entry_id = getattr(entry, "entry_id", "entry_unspecified")
        return result.to_checkin(entry_id=entry_id)

    def predict_batch(self, diary_texts: list[str]) -> list[EmotionDiaryResult]:
        return [self.predict(t) for t in diary_texts]
