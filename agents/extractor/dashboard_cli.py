"""CLI ponte em JSON (stdin/stdout) entre o dashboard Next.js e os módulos de IA."""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import sys
import tempfile
import unicodedata
from dataclasses import asdict
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
import ollama

from agents.copilot.contracts import DiaryRecord, Query, ThemePrediction
from agents.copilot.model import OllamaGenerator
from agents.copilot.retriever import Retriever
from agents.copilot.service import CopilotService
from agents.copilot.storage import DiaryStore
from agents.extractor.config import Settings
from agents.extractor.contracts import (
    Agent1Output,
    EvidenceSpan,
    IndicioRisco,
    MacroTema,
    Sentimento,
    SubTemaItem,
)
from agents.extractor.service import Agent1Service, analyze_polarity, validate_polarity
from agents.extractor.technical_support import (
    _SUPPORT_LENGTH,  # noqa: F401
    _SUPPORT_MODEL_DEFAULT,  # noqa: F401
    _psychology_support_error,  # noqa: F401
    _support_model_name,  # noqa: F401
    _usable_technical_answer,  # noqa: F401
)
from agents.extractor.technical_support import (
    _psychology_support as _run_psychology_support,
)
from agents.extractor.wheel import SubtopicWheelTracker
from agents.shared.ollama_client import build_local_http_client
from data.taxonomy import SAFEGUARD_CLASS, remap_legacy_label

_PT_POSITIVE = {
    "feliz", "alegre", "alegria", "bem", "calmo", "calma", "tranquilo", "tranquila",
    "grato", "grata", "gratidao", "gratidão", "orgulho", "leve", "esperanca", "esperança",
    "animado", "animada", "otimo", "ótimo", "melhor", "melhorou", "consegui", "apoio",
    "acolhido", "acolhida", "carinho", "descansado", "descansada", "paz", "alivio", "alívio",
}
_PT_NEGATIVE = {
    "triste", "tristeza", "choro", "chorei", "luto", "aperto", "angustia", "angústia",
    "ansioso", "ansiosa", "ansiedade", "medo", "pavor", "panico", "pânico", "raiva",
    "odio", "ódio", "explodir", "pessimo", "péssimo", "horrivel", "horrível", "cansado",
    "cansada", "exausto", "exausta", "esgotado", "esgotada", "sobrecarga", "pressao",
    "pressão", "insonia", "insônia", "pesadelo", "culpa", "vergonha", "sozinho", "sozinha",
    "solidao", "solidão", "desespero", "vazio", "desanimado", "desanimada", "briga",
    "conflito", "prova", "reprovar", "demissao", "demissão", "divida", "dívida", "dor",
    "dores", "repulsa", "nojo", "nojento", "nojenta", "asco", "asqueroso", "asquerosa",
    "nausea", "náusea", "estragado", "estragada", "podre", "aversao", "aversão",
}
_PT_RISK = {
    "explodir", "matar", "morrer", "suicidio", "suicídio", "me machucar", "automutil",
    "nao aguento", "não aguento", "desaparecer", "acabar com tudo", "sem saida", "sem saída",
}

_THEME_SUBTOPIC_RULES: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {
    "autopercepcao": [
        ("Autocrítica e insegurança", "Dúvidas sobre o próprio valor, culpa ou sentimento de incapacidade.", ("culpa", "incapaz", "feio", "inutil", "inútil", "vergonha", "compare", "erro", "fracass", "fraude")),
        ("Autoimagem e identidade", "Percepções sobre aparência, postura, identidade e aceitação pessoal.", ("espelho", "imagem", "corpo", "identidade", "insuficien")),
        ("Autoconfiança e autovalorização", "Reconhecimento das próprias conquistas e limites saudáveis.", ("orgulho", "consegui", "capaz", "limites", "merec", "cuidei")),
    ],
    "vinculos": [
        ("Conflito e tensão familiar", "Atritos, cobranças ou discussões no convívio familiar.", ("briga", "discuss", "pai", "mae", "mãe", "irmao", "irmão", "filho", "casa", "cobranca")),
        ("Saudade e vínculo afetivo", "Relatos de apoio, acolhimento ou saudade entre familiares.", ("saudade", "abraco", "abraço", "apoio", "familia", "família", "junto", "carinho")),
        ("Impulsos e conflito interpessoal", "Reações de raiva, ciúme, término ou conflito com outra pessoa.", ("raiva", "explodir", "ciume", "ciúme", "termino", "término", "distanci", "irritad", "traic", "traiç")),
        ("Afeto e reciprocidade", "Vivências de alegria, conexão, amizade ou cuidado mútuo.", ("feliz", "amor", "namor", "amigo", "amiga", "acolh", "convers")),
    ],
    "desempenho": [
        ("Sobrecarga e prazos", "Menções a excesso de demandas, pressão por metas ou prazos no trabalho.", ("prazo", "meta", "chefe", "cobranca", "cobrança", "hora extra", "sobrecarga", "reuniao", "reunião", "trabalho", "emprego")),
        ("Ansiedade com provas e notas", "Preocupação, medo ou desgaste ligados a exames e entregas acadêmicas.", ("prova", "exame", "nota", "faculdade", "escola", "tcc", "reprovar", "estudar", "materia", "matéria")),
        ("Preocupação financeira", "Insegurança com contas, dívidas, orçamento ou renda.", ("divida", "dívida", "boleto", "conta", "dinheiro", "pagar", "aluguel", "gasto", "caro", "salario", "salário")),
        ("Reconhecimento e progresso", "Senso de evolução, foco, aprendizado ou realização profissional/acadêmica.", ("elogio", "promoc", "promov", "carreira", "projeto", "conquista", "aprendi", "passei", "consegui")),
    ],
    "fisico": [
        ("Insônia e privação de sono", "Dificuldade para dormir, despertares ou cansaço ao acordar.", ("insonia", "insônia", "dormir", "sono", "madrugada", "pesadelo", "acord")),
        ("Sintomas físicos e fadiga", "Mal-estar corporal, aperto no peito, dores ou falta de energia.", ("peito", "dor", "cabeca", "cabeça", "corpo", "cans", "exaust", "fadiga", "taquicardia", "estomago", "estômago")),
        ("Cuidado médico e tratamento", "Referências a consultas, medicação, terapia ou hábitos corporais.", ("remedio", "remédio", "medico", "médico", "terapia", "exame", "caminh")),
    ],
    "rupturas": [
        ("Luto e dor da perda", "Sofrimento profundo por ausência, morte, choro ou aperto emocional.", ("luto", "perda", "morreu", "falec", "velorio", "velório", "enterro", "chorei", "choro", "saudade", "ausencia", "ausência")),
        ("Elaboração emocional da ausência", "Abalo intenso frente a perdas irreparáveis ou memórias afetivas.", ("pessimo", "péssimo", "triste", "vazio", "pesado", "dificil", "difícil", "cicatriz")),
    ],
    "outros": [
        ("Vivência cotidiana", "Registro geral de humor, rotina ou percepção do dia.", ()),
    ],
}

_THEME_DEFAULT_SUBTOPIC: dict[str, tuple[str, str]] = {
    "autopercepcao": ("Autoimagem e valor próprio", "Percepções sobre capacidade pessoal, culpa, identidade ou confiança."),
    "vinculos": ("Vínculos e relações", "Dinâmicas familiares, afetivas, amizades e conflitos interpessoais."),
    "desempenho": ("Trabalho, estudos e finanças", "Demandas profissionais, acadêmicas, metas ou preocupações financeiras."),
    "fisico": ("Saúde, corpo e sono", "Percepções sobre bem-estar físico, sintomas, energia e descanso."),
    "rupturas": ("Perdas e luto", "Elaboração de perdas por morte, saudade intensa e ausência."),
    "outros": ("Contexto emocional geral", "Relato aberto sem macro-tema predominante único."),
}


def _to_macro_enum(raw_theme: str) -> MacroTema:
    try:
        return MacroTema(raw_theme)
    except ValueError:
        return MacroTema.OUTROS


def _map_emotion_to_sentimento(primary_emotion: str | None, polarity: float) -> Sentimento:
    mapping = {
        "alegria": Sentimento.ALEGRIA,
        "calma": Sentimento.CALMA,
        "afeto": Sentimento.ALEGRIA,
        "esperanca": Sentimento.ALEGRIA,
        "tristeza": Sentimento.TRISTEZA,
        "raiva": Sentimento.RAIVA,
        "medo": Sentimento.MEDO,
        "ansiedade": Sentimento.PREOCUPACAO,
        "nojinho": Sentimento.FRUSTRACAO,
        "tedio": Sentimento.FRUSTRACAO,
        "vergonha": Sentimento.FRUSTRACAO,
        "inveja": Sentimento.FRUSTRACAO,
    }
    if primary_emotion and primary_emotion in mapping:
        return mapping[primary_emotion]
    if polarity >= 0.25:
        return Sentimento.ALEGRIA
    if polarity <= -0.25:
        return Sentimento.TRISTEZA
    return Sentimento.NAO_IDENTIFICADO


def _has_textual_risk(text: str) -> bool:
    """Indício textual de risco: só frases/léxico de risco, não a categoria emocional prevista."""
    lower = (text or "").lower()
    return any(kw in lower for kw in _PT_RISK)


def _compute_hybrid_polarity(
    text: str,
    primary_emotion: str | None = None,
    textual_risk: bool = False,
) -> tuple[float, float]:
    """Polaridade textual híbrida (VADER + léxico PT-BR).

    Ausência de evidência lexical/VADER → score ~0 (não herda sinal da emoção prevista).
    ``primary_emotion`` permanece na assinatura por compatibilidade e não altera o score.
    Clamp negativo só com indício textual de risco (_PT_RISK), separado de is_risk_emotion.
    """
    _ = primary_emotion  # emoção prevista ≠ polaridade textual
    vader = analyze_polarity(text)
    tokens = re.findall(r"[\wà-úÀ-Ú]+", text.lower())
    pos_hits = sum(1 for tok in tokens if tok in _PT_POSITIVE)
    neg_hits = sum(1 for tok in tokens if tok in _PT_NEGATIVE)

    score = vader.score
    if abs(score) < 0.08:
        lex_diff = pos_hits - neg_hits
        if lex_diff > 0:
            score = min(0.85, 0.35 + 0.18 * lex_diff)
        elif lex_diff < 0:
            score = max(-0.9, -0.35 - 0.18 * abs(lex_diff))
        # else: sem evidência → permanece o VADER (~0); não inferir de emoção/contingência
    if textual_risk and score > -0.45:
        score = min(score, -0.65)
    return round(max(-1.0, min(1.0, score)), 4), round(vader.score, 4)


def _split_clauses_with_spans(text: str) -> list[tuple[str, int, int]]:
    clauses: list[tuple[str, int, int]] = []
    for match in re.finditer(r"[^.!?\n;]+(?:[.!?\n;]+)?", text):
        raw = match.group(0)
        if not raw.strip():
            continue
        lead = len(raw) - len(raw.lstrip())
        trail = len(raw) - len(raw.rstrip())
        start = match.start() + lead
        end = match.end() - trail
        if end > start:
            clauses.append((text[start:end], start, end))
    if not clauses and text.strip():
        s = len(text) - len(text.lstrip())
        e = len(text.rstrip())
        clauses.append((text[s:e], s, e))
    return clauses


def _match_audio_window(
    quote_text: str, audio_segments: list[dict[str, Any]] | None
) -> tuple[float | None, float | None]:
    if not audio_segments:
        return None, None
    q_words = set(re.findall(r"\w+", quote_text.lower()))
    for seg in audio_segments:
        seg_text = str(seg.get("text", "")).lower()
        seg_words = set(re.findall(r"\w+", seg_text))
        if q_words and seg_words and len(q_words & seg_words) >= max(1, min(3, len(q_words) // 2)):
            return seg.get("start"), seg.get("end")
    return None, None


_POSITIVE_KEYWORDS = frozenset({
    "orgulho", "consegui", "capaz", "merec", "cuidei", "elogio",
    "promoc", "promov", "conquista", "aprendi", "passei",
})


def _fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _keyword_matches(folded_clause: str, keyword: str) -> bool:
    kw = _fold_text(keyword)
    pattern = rf"\b{re.escape(kw)}"
    for match in re.finditer(pattern, folded_clause):
        if keyword in _POSITIVE_KEYWORDS:
            prefix = folded_clause[max(0, match.start() - 24) : match.start()]
            if re.search(r"\b(?:nao|nem|nunca|jamais|sem)\s+(?:\w+\s+){0,2}$", prefix):
                continue
        return True
    return False


def _detect_subtopics_structural(
    macro_tema: str,
    clauses: list[tuple[str, int, int]],
    audio_segments: list[dict[str, Any]] | None = None,
) -> list[SubTemaItem]:
    try:
        canonical_macro = remap_legacy_label(macro_tema)
    except ValueError:
        canonical_macro = SAFEGUARD_CLASS
    rules = _THEME_SUBTOPIC_RULES[canonical_macro]
    found: dict[str, tuple[str, list[EvidenceSpan]]] = {}
    fallback_spans: list[EvidenceSpan] = []

    for clause_text, start, end in clauses:
        folded = _fold_text(clause_text)
        matched_rule = None
        for title, desc, keywords in rules:
            if any(_keyword_matches(folded, kw) for kw in keywords):
                matched_rule = (title, desc)
                break

        a_start, a_end = _match_audio_window(clause_text, audio_segments)
        span = EvidenceSpan(
            quote_text=clause_text[:500],
            start_char=start,
            end_char=min(end, start + 500),
            audio_start_sec=a_start,
            audio_end_sec=a_end,
        )
        if not matched_rule:
            fallback_spans.append(span)
            continue

        title, desc = matched_rule
        if title not in found:
            found[title] = (desc, [span])
        elif len(found[title][1]) < 3:
            found[title][1].append(span)

    if not found and fallback_spans:
        default_title, default_desc = _THEME_DEFAULT_SUBTOPIC.get(
            canonical_macro,
            ("Contexto emocional geral", "Relato aberto sem macro-tema predominante único."),
        )
        found[default_title] = (default_desc, fallback_spans[:3])

    return [
        SubTemaItem(nome=name, descricao=desc, evidencias=spans)
        for name, (desc, spans) in list(found.items())[:3]
    ]


def _detect_ollama_model(host: str, preferred: str | None, *, allow_fallback: bool = True) -> str | None:
    try:
        with build_local_http_client(timeout=2.0, client_cls=httpx.Client) as client:
            resp = client.get(f"{host.rstrip('/')}/api/tags")
            if resp.status_code != 200:
                return None
            models = [str(m.get("name", "")) for m in resp.json().get("models", []) if m.get("name")]
    except (httpx.HTTPError, ValueError):
        return None
    if not models:
        return None
    if preferred and any(m == preferred or m.startswith(f"{preferred}:") for m in models):
        return preferred
    if not allow_fallback:
        return None
    default_model = Settings().model
    if any(m == default_model or m.startswith(f"{default_model}:") for m in models):
        return default_model
    return models[0]


def _entry_uuid(raw_id: str) -> UUID:
    try:
        return UUID(str(raw_id))
    except ValueError:
        return uuid5(NAMESPACE_URL, f"diario-entry:{raw_id}")


def _parse_datetime(raw: Any) -> datetime:
    if isinstance(raw, (int, float)):
        ts = float(raw) / 1000.0 if float(raw) > 1e11 else float(raw)
        return datetime.fromtimestamp(ts, tz=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _modalidade(raw: str | None) -> str:
    return "audio" if raw == "audio" else "texto"


def _resolve_macro_theme(dist: Any) -> tuple[str, float]:
    # Preserve the predictor's abstention; the UI must show the class the MLP accepted.
    return str(dist.primary_theme), float(dist.confidence)


_REPO_ROOT = Path(__file__).resolve().parents[2]
_DIST_DIR = _REPO_ROOT / "dist"
_EMOTION_MODEL_PATH = _DIST_DIR / "emotion_classifier.joblib"

_EMOTION_PREDICTOR: Any = None
_EMOTION_ARTIFACT_META: dict[str, Any] | None = None
_THEME_PREDICTOR: Any = None
_THEME_ARTIFACT_META: dict[str, Any] | None = None


def _reset_theme_predictor_cache() -> None:
    """Usado por testes ao trocar THEME_MODEL_DIR / THEME_MODEL_PROFILE."""
    global _THEME_PREDICTOR, _THEME_ARTIFACT_META
    _THEME_PREDICTOR = None
    _THEME_ARTIFACT_META = None


def _reset_emotion_predictor_cache() -> None:
    """Usado por testes ao trocar EMOTION_MODEL_DIR / EMOTION_MODEL_PROFILE."""
    global _EMOTION_PREDICTOR, _EMOTION_ARTIFACT_META
    _EMOTION_PREDICTOR = None
    _EMOTION_ARTIFACT_META = None


def _emotion_status(*, ready: bool, compatible: bool | None = None) -> dict[str, Any]:
    from models.emotion_artifacts import resolve_emotion_artifact_paths

    paths = resolve_emotion_artifact_paths(root=_REPO_ROOT)
    return paths.public_status(ready=ready, compatible=compatible)


def _get_emotion_predictor() -> Any:
    global _EMOTION_PREDICTOR, _EMOTION_ARTIFACT_META
    if _EMOTION_PREDICTOR is None:
        from models.emotion_artifacts import (
            resolve_emotion_artifact_paths,
            validate_emotion_artifacts,
        )
        from models.emotion_predictor import EmotionDiaryPredictor

        paths = resolve_emotion_artifact_paths(root=_REPO_ROOT)
        if paths.configured_explicitly:
            validate_emotion_artifacts(paths)
        _EMOTION_PREDICTOR = EmotionDiaryPredictor(
            model_path=paths.model_path,
            allow_contingency_fallback=paths.allows_contingency_fallback,
            model_profile=paths.selected,
            validate_pipeline=paths.configured_explicitly,
        )
        _EMOTION_ARTIFACT_META = paths.public_status(ready=True, compatible=True)
        _EMOTION_ARTIFACT_META["modelSource"] = _EMOTION_PREDICTOR.model_source
        _EMOTION_ARTIFACT_META["heuristicProfile"] = _EMOTION_PREDICTOR.heuristic_profile
        _EMOTION_ARTIFACT_META["heuristicRevisions"] = {
            "r1": _EMOTION_PREDICTOR.r1_revision,
            "r3": _EMOTION_PREDICTOR.r3_revision,
            "r4": _EMOTION_PREDICTOR.r4_revision,
        }
    return _EMOTION_PREDICTOR


def _theme_status(*, ready: bool, compatible: bool | None = None) -> dict[str, Any]:
    from models.theme_artifacts import resolve_theme_artifact_paths

    paths = resolve_theme_artifact_paths(root=_REPO_ROOT)
    return paths.public_status(ready=ready, compatible=compatible)


def _get_theme_predictor() -> Any:
    global _THEME_PREDICTOR, _THEME_ARTIFACT_META
    if _THEME_PREDICTOR is None:
        from models.predictor import ClinicalThemePredictor
        from models.theme_artifacts import (
            check_theme_classes_file,
            resolve_theme_artifact_paths,
            validate_theme_artifacts,
        )

        paths = resolve_theme_artifact_paths(root=_REPO_ROOT)
        vectorizer_path = validate_theme_artifacts(paths)
        classes_ok = check_theme_classes_file(paths)
        if classes_ok is False:
            raise ValueError(
                f"theme_classes.json incompatível com a taxonomia de 6 macrotemas "
                f"(seleção '{paths.selected}')."
            )
        _THEME_PREDICTOR = ClinicalThemePredictor(
            model_path=paths.model_path,
            vectorizer_path=vectorizer_path,
        )
        _THEME_ARTIFACT_META = paths.public_status(ready=True, compatible=classes_ok is not False)
    return _THEME_PREDICTOR


def _analyze_batch(payload: dict[str, Any]) -> dict[str, Any]:
    patient_id = str(payload.get("patient_id") or "PACIENTE")
    entries = payload.get("entries") or []
    use_ollama = bool(payload.get("use_ollama", False))
    requested_model = payload.get("model_name")
    max_subtemas = int(payload.get("max_subtemas") or 24)

    predictor = _get_theme_predictor()
    settings = Settings()
    selected_ollama_model = (
        _detect_ollama_model(settings.host, requested_model) if use_ollama else None
    )
    agent1_service = (
        Agent1Service(
            ollama_url=settings.host,
            model_name=selected_ollama_model,
            settings=Settings(
                model=selected_ollama_model,
                host=settings.host,
                timeout_seconds=max(90, int(payload.get("timeout_seconds") or 120)),
            ),
        )
        if selected_ollama_model
        else None
    )

    analyzed_entries: list[dict[str, Any]] = []
    wheel_inputs: list[Agent1Output] = []

    for raw in entries:
        entry_id = str(raw["id"])
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        created_dt = _parse_datetime(raw.get("created_at"))
        modal = _modalidade(raw.get("input_type"))
        primary_emotion = raw.get("primary_emotion")
        audio_segments = raw.get("audio_segments")

        breakdown = predictor.destrinchar_diario(text)
        macro_str = str(breakdown.global_theme)
        macro_conf = float(breakdown.global_confidence)
        is_theme_fallback = bool(
            breakdown.global_abstention_reason is not None and macro_str == SAFEGUARD_CLASS
        )

        agent1_out: Agent1Output | None = None
        theme_tag = (_THEME_ARTIFACT_META or _theme_status(ready=True)).get("selected", "v1")
        analysis_source = f"theme_mlp:{theme_tag}+estrutural"

        if agent1_service is not None:
            try:
                agent1_out = agent1_service.process(
                    patient_id=patient_id,
                    text=text,
                    macro_tema=macro_str,
                    confidence=macro_conf,
                    modalidade=modal,
                    audio_segments=audio_segments,
                )
                analysis_source = f"theme_mlp:{theme_tag}+agent1_ollama:{selected_ollama_model}"
            except (httpx.HTTPError, ValueError, RuntimeError):
                agent1_out = None

        if agent1_out is None:
            clauses = _split_clauses_with_spans(text)
            textual_risk = _has_textual_risk(text)
            polarity_score, vader_raw = _compute_hybrid_polarity(
                text, primary_emotion, textual_risk
            )
            sentimento = _map_emotion_to_sentimento(primary_emotion, polarity_score)
            subtemas = _detect_subtopics_structural(macro_str, clauses, audio_segments)
            # Risco em agent1 = evidência textual; is_risk_emotion permanece no registro de emoção.
            risco = IndicioRisco.PRESENTE if textual_risk else IndicioRisco.NAO_IDENTIFICADO
            vader_pol = analyze_polarity(text)
            val_metrics = validate_polarity(sentimento, vader_pol)
            _ = vader_raw  # disponível para auditoria; validation.nlp_* permanece VADER cru
            agent1_out = Agent1Output(
                entry_id=_entry_uuid(entry_id),
                patient_id=patient_id,
                created_at=created_dt,
                macro_tema_validado=_to_macro_enum(macro_str),
                confianca_macro_tema=round(max(0.0, min(1.0, macro_conf)), 4),
                subtemas=subtemas,
                sentimento_predominante=sentimento,
                score_polaridade=polarity_score,
                indicio_textual_risco=risco,
                modalidade=modal,
                validation=val_metrics,
            )

        agent1_out = agent1_out.model_copy(update={"entry_id": _entry_uuid(entry_id), "created_at": created_dt})
        wheel_inputs.append(agent1_out)
        analyzed_entries.append(
            {
                "entry_id": entry_id,
                "macro_tema": agent1_out.macro_tema_validado.value,
                "macro_confidence": float(agent1_out.confianca_macro_tema),
                "theme_percentages": breakdown.theme_percentages,
                "topic_weights": breakdown.topic_weights,
                "composition_percentages": breakdown.composition_percentages,
                "coverage_ratio": round(float(breakdown.coverage_ratio), 4),
                "theme_is_fallback": is_theme_fallback,
                "segments": [
                    {
                        "text": seg.quote,
                        "theme": seg.theme,
                        "confidence": seg.confidence,
                        "start_char": seg.start_char,
                        "end_char": seg.end_char,
                    }
                    for seg in breakdown.segments
                ],
                "polarity_score": float(agent1_out.score_polaridade),
                "analysis_source": analysis_source,
                "agent1": agent1_out.model_dump(mode="json"),
            }
        )

    wheel = SubtopicWheelTracker(max_total_subtemas=max_subtemas).build_wheel(
        wheel_inputs,
        patient_id=patient_id,
        periodo=str(payload.get("periodo") or "Período selecionado"),
    )
    return {"analyzed_entries": analyzed_entries, "wheel": wheel.to_dict()}


def _build_wheel(payload: dict[str, Any]) -> dict[str, Any]:
    patient_id = str(payload.get("patient_id") or "PACIENTE")
    max_subtemas = int(payload.get("max_subtemas") or 24)
    current_outputs = [Agent1Output.model_validate(item) for item in (payload.get("current_outputs") or [])]
    previous_outputs = [Agent1Output.model_validate(item) for item in (payload.get("previous_outputs") or [])]

    tracker = SubtopicWheelTracker(max_total_subtemas=max_subtemas)
    wheel = tracker.build_wheel(
        current_outputs,
        patient_id=patient_id,
        periodo=str(payload.get("periodo") or "Período atual"),
    )
    longitudinal = tracker.compare_periods(
        current_outputs,
        previous_outputs,
        patient_id=patient_id,
        current_label=str(payload.get("periodo") or "Período atual"),
        previous_label=str(payload.get("previous_label") or "Período anterior"),
    )
    return {
        "wheel": wheel.to_dict(),
        "longitudinal": asdict(longitudinal),
    }


def _extract_report(payload: dict[str, Any]) -> dict[str, Any]:
    encoded = payload.get("content_base64")
    if not isinstance(encoded, str) or not encoded:
        return {"error": "invalid_pdf"}

    try:
        pdf_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError, TypeError):
        return {"error": "invalid_pdf"}

    if not pdf_bytes:
        return {"error": "invalid_pdf"}
    if len(pdf_bytes) > 50 * 1024 * 1024:
        return {"error": "file_too_large"}

    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(pdf_bytes), strict=False)
        if reader.is_encrypted or len(reader.pages) > 300:
            return {"error": "unsupported_pdf"}

        pages = []
        total_chars = 0
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if not page_text:
                continue
            section = f"[Página {page_number}]\n{page_text}"
            total_chars += len(section)
            if total_chars > 500_000:
                return {"error": "report_too_large"}
            pages.append(section)
    except Exception:  # noqa: BLE001
        return {"error": "invalid_pdf"}

    text = "\n\n".join(pages).strip()
    if not text:
        return {"error": "no_text"}
    return {"text": text}


def _normalize_rag_question(question: str) -> str:
    search_request = re.fullmatch(
        r"(?:pesquise|pesquisar|busque|buscar|procure|procurar|encontre|localize)\s+"
        r"(?:(?:sobre|por|a respeito de)\s+)?(?:o\s+)?"
        r"(?:termo|c[oó]digo|palavra|express[aã]o)\s*:?[ \t]*(.+?)[?.!]*",
        question.strip(),
        flags=re.IGNORECASE,
    )
    if not search_request:
        return question
    subject = search_request.group(1).strip(" \t:?.!")
    return f"O que os registros dizem sobre {subject}?" if subject else question


def _psychology_support(payload: dict[str, Any]) -> dict[str, Any]:
    return _run_psychology_support(
        payload,
        detect_model=_detect_ollama_model,
        client_factory=ollama.Client,
    )


def _rag_query(payload: dict[str, Any]) -> dict[str, Any]:
    raw_pid = str(payload.get("patient_id") or "PACIENTE")
    safe_pid = re.sub(r"[^A-Za-z0-9_-]", "_", raw_pid)[:80] or "PACIENTE"
    question = _normalize_rag_question(str(payload.get("question") or "").strip())
    mode = "ollama" if payload.get("generation_mode") == "ollama" else "extractive"
    if mode == "ollama":
        return _psychology_support({"question": question})
    raw_top_k = payload.get("top_k")
    top_k = max(1, min(5, int(4 if raw_top_k in (None, "") else raw_top_k)))
    entries = payload.get("entries") or []

    with tempfile.TemporaryDirectory() as tmpdir:
        store = DiaryStore(os.path.join(tmpdir, "rag.sqlite"))
        for idx, raw in enumerate(entries):
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            rec_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(raw.get("id") or idx))[:80]
            theme = raw.get("macro_tema")
            pred = (
                ThemePrediction(status="ok", primary_theme=str(theme), model_version="clinical_mlp_v1")
                if theme
                else ThemePrediction(status="not_requested")
            )
            store.save(
                DiaryRecord(
                    record_id=rec_id,
                    patient_id=safe_pid,
                    recorded_at=_parse_datetime(raw.get("created_at")),
                    original_text=text[:19500],
                    source_title=str(
                        raw.get("source_title")
                        or f"Diário ({raw.get('input_type') or 'texto'})"
                    )[:4096],
                    classification=pred,
                    synthetic=True,
                )
            )

        retriever = Retriever(backend="bm25")
        generator = None
        if mode == "ollama":
            settings = Settings()
            model_name = _detect_ollama_model(settings.host, payload.get("model_name")) or settings.model
            generator = OllamaGenerator(model=model_name, host=settings.host, timeout=120)

        service = CopilotService(store=store, retriever=retriever, generator=generator)
        all_records = store.list_records(Query(patient_id=safe_pid, question=question))
        report_records = [
            record for record in all_records
            if record.source_title.casefold().startswith("relat")
        ]
        if report_records:
            report_ids = {record.record_id for record in report_records}
            diary_records = [record for record in all_records if record.record_id not in report_ids]

            def select_source_diverse_evidence(eligible, limit):
                if limit < 2 or not diary_records:
                    return retriever.search(eligible, question, top_k=limit)
                selected = []
                for group in (diary_records, report_records):
                    selected.extend(retriever.search(group, question, top_k=1))
                ranked = retriever.search(eligible, question, top_k=20)
                seen = {item.chunk_id for item in selected}
                for item in ranked:
                    if item.chunk_id not in seen:
                        selected.append(item)
                        seen.add(item.chunk_id)
                    if len(selected) >= limit:
                        break
                return selected[:limit]

            select_evidence = select_source_diverse_evidence
        else:
            select_evidence = None

        ans = service.answer(
            Query(patient_id=safe_pid, question=question),
            generation_mode=mode,
            top_k=top_k,
            select_evidence=select_evidence,
        )
        return ans.model_dump(mode="json")


def _agent2_query(payload: dict[str, Any]) -> dict[str, Any]:
    from agents.copilot.tcc_rag import TCC_ROOT, TCCRetriever, TCCStore, load_tcc_directory
    from agents.correlator import Agent2Orchestrator, Agent2Request, OllamaAgent2LLM
    from agents.extractor.tools import Agent1Store, Agent1StoredEntry, Agent1Toolbox

    raw_pid = payload.get("patient_id")
    safe_pid = re.sub(r"[^A-Za-z0-9_-]", "_", str(raw_pid))[:80] if raw_pid else None
    question = str(payload.get("question") or "").strip()
    mode = "ollama" if payload.get("generation_mode") == "ollama" else "extractive"
    top_k = max(1, min(5, int(payload.get("top_k") or 4)))
    entries = payload.get("entries") or []
    use_dense = bool(payload.get("use_dense", True))
    ref_time = _parse_datetime(payload["reference_time"]) if payload.get("reference_time") else None

    with tempfile.TemporaryDirectory() as tmpdir:
        agent1_db = payload.get("agent1_db") or os.path.join(tmpdir, "agent1.sqlite3")
        store = Agent1Store(agent1_db)
        if safe_pid and entries:
            for idx, raw in enumerate(entries):
                text = str(raw.get("text") or "").strip()
                if not text:
                    continue
                rec_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(raw.get("id") or idx))[:80]
                created_dt = _parse_datetime(raw.get("created_at"))
                if isinstance(raw.get("agent1"), dict):
                    agent1_out = Agent1Output.model_validate(
                        {**raw["agent1"], "patient_id": safe_pid}
                    )
                else:
                    macro_str = str(raw.get("macro_tema") or SAFEGUARD_CLASS)
                    subtemas = _detect_subtopics_structural(
                        macro_str, _split_clauses_with_spans(text)
                    )
                    agent1_out = Agent1Output(
                        entry_id=_entry_uuid(rec_id),
                        patient_id=safe_pid,
                        created_at=created_dt,
                        macro_tema_validado=_to_macro_enum(macro_str),
                        confianca_macro_tema=float(raw.get("macro_confidence") or 0.5),
                        subtemas=subtemas,
                        sentimento_predominante=Sentimento.NAO_IDENTIFICADO,
                        score_polaridade=float(raw.get("polarity_score") or 0.0),
                        indicio_textual_risco=IndicioRisco.NAO_IDENTIFICADO,
                        modalidade=_modalidade(raw.get("input_type")),
                    )
                store.save(
                    Agent1StoredEntry(
                        record_id=rec_id,
                        patient_id=safe_pid,
                        recorded_at=created_dt,
                        treated_text=text[:19500],
                        anonymized=bool(raw.get("anonymized", True)),
                        source_title=f"Diário ({raw.get('input_type') or 'texto'})",
                        agent1=agent1_out,
                    )
                )

        tcc_db = payload.get("tcc_db") or os.path.join(tmpdir, "tcc.sqlite3")
        tcc_store = TCCStore(tcc_db)
        if not payload.get("tcc_db"):
            load_tcc_directory(tcc_store, TCC_ROOT)
        tcc_retriever = TCCRetriever(tcc_store, use_dense=use_dense)

        llm = None
        if mode == "ollama":
            settings = Settings()
            model_name = _detect_ollama_model(settings.host, payload.get("model_name")) or settings.model
            llm = OllamaAgent2LLM(model=model_name, host=settings.host, timeout=120)

        orchestrator = Agent2Orchestrator(Agent1Toolbox(store), tcc_retriever, llm=llm)
        ans = orchestrator.answer(
            Agent2Request(
                patient_id=safe_pid,
                question=question,
                reference_time=ref_time,
                generation_mode=mode,
                top_k=top_k,
            )
        )
        return ans.model_dump(mode="json")


def _word_cloud(payload: dict[str, Any]) -> dict[str, Any]:
    from agents.extractor.wordcloud import extract_word_cloud

    return extract_word_cloud(payload.get("entries") or [])


def _emotion(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        text = payload
    elif isinstance(payload, dict):
        text = str(payload.get("text") or "")
    else:
        raise TypeError("Payload inválido para emotion; esperado objeto com 'text'.")
    return _get_emotion_predictor().predict(text).to_dict()


def _warmup() -> dict[str, Any]:
    _get_emotion_predictor()
    theme_predictor = _get_theme_predictor()
    vectorizer = getattr(theme_predictor, "vectorizer", None)
    load_fn = getattr(vectorizer, "_load", None) if vectorizer is not None else None
    if callable(load_fn):
        load_fn()
    theme = dict(_THEME_ARTIFACT_META or _theme_status(ready=True))
    emotion = dict(_EMOTION_ARTIFACT_META or _emotion_status(ready=True))
    return {"warm": True, "theme": theme, "emotion": emotion}


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, UUID):
        return str(obj)
    if hasattr(obj, "item") and callable(obj.item):
        return obj.item()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _dispatch(command: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("O conteúdo da requisição deve ser um objeto JSON.")

    if command == "ping":
        return {"pong": True}
    if command == "warmup":
        return _warmup()
    if command == "theme-status":
        from models.theme_artifacts import (
            check_theme_classes_file,
            resolve_theme_artifact_paths,
            validate_theme_artifacts,
        )

        paths = resolve_theme_artifact_paths(root=_REPO_ROOT)
        try:
            validate_theme_artifacts(paths)
            ready = True
            error = None
        except FileNotFoundError as exc:
            ready = False
            error = str(exc)
        compatible = check_theme_classes_file(paths)
        status = paths.public_status(
            ready=ready,
            compatible=None if compatible is None else compatible,
        )
        if error:
            status["error"] = error
        return {"theme": status}
    if command == "emotion-status":
        from models.emotion_artifacts import (
            resolve_emotion_artifact_paths,
            validate_emotion_artifacts,
            validate_emotion_pipeline,
        )

        paths = resolve_emotion_artifact_paths(root=_REPO_ROOT)
        error = None
        compatible: bool | None = None
        ready = False
        model_source = None
        try:
            if paths.configured_explicitly:
                validate_emotion_artifacts(paths)
            if paths.model_path.is_file():
                from models.emotion_net import EmotionPipeline

                pipe = EmotionPipeline.load(paths.model_path)
                validate_emotion_pipeline(pipe, selected=paths.selected)
                ready = True
                compatible = True
                n_feat = int(getattr(pipe, "n_features", 0) or 0)
                model_source = (
                    "baseline_tfidf"
                    if paths.selected == "baseline-tfidf"
                    else ("contingency" if n_feat == 200 else "legacy_dist")
                )
            elif paths.allows_contingency_fallback:
                ready = True
                compatible = True
                model_source = "contingency"
            else:
                raise FileNotFoundError(
                    f"Artefato emocional ausente para '{paths.selected}'."
                )
        except (OSError, TypeError, ValueError, FileNotFoundError, RuntimeError) as exc:
            ready = False
            compatible = False if paths.configured_explicitly else None
            error = str(exc)
        status = paths.public_status(ready=ready, compatible=compatible)
        if model_source:
            status["modelSource"] = model_source
        if error:
            status["error"] = error
        return {"emotion": status}
    if command == "emotion":
        result = _get_emotion_predictor().predict(str(payload.get("text") or ""))
        return result.to_dict()
    if command == "analyze-batch":
        return _analyze_batch(payload)
    if command == "build-wheel":
        return _build_wheel(payload)
    if command == "psychology-support":
        return _psychology_support(payload)
    if command == "rag-query":
        return _rag_query(payload)
    if command == "extract-report":
        return _extract_report(payload)
    if command == "agent2-query":
        return _agent2_query(payload)
    if command == "word-cloud":
        from agents.extractor.wordcloud import extract_word_cloud

        return extract_word_cloud(payload.get("entries") or [])

    raise ValueError(f"Comando desconhecido: {command}")


def _serve() -> int:
    real_stdout = sys.stdout
    while True:
        line = sys.stdin.readline()
        if line == "":
            break
        stripped = line.strip()
        if not stripped:
            continue

        req_id: Any = None
        try:
            req = json.loads(stripped)
            if not isinstance(req, dict):
                raise TypeError("Requisição NDJSON deve ser um objeto JSON.")
            req_id = req.get("id")
            cmd = req.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                raise ValueError("Campo 'command' inválido.")
            payload = req.get("payload")
            if payload is None:
                payload = {}

            sys.stdout = sys.stderr
            try:
                result = _dispatch(cmd, payload)
            finally:
                sys.stdout = real_stdout
            response: dict[str, Any] = {"id": req_id, "ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001
            sys.stdout = real_stdout
            msg = re.sub(r"\s+", " ", str(exc)).strip()[:500] or type(exc).__name__
            response = {"id": req_id, "ok": False, "error": msg}

        real_stdout.write(json.dumps(response, ensure_ascii=False, default=_json_default) + "\n")
        real_stdout.flush()
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")

    cmd = sys.argv[1] if len(sys.argv) > 1 else "analyze-batch"
    if cmd == "serve":
        return _serve()

    raw_in = sys.stdin.read()
    try:
        payload = json.loads(raw_in) if raw_in.strip() else {}
    except json.JSONDecodeError:
        if cmd != "emotion":
            raise
        payload = {"text": raw_in}

    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        result = _dispatch(cmd, payload)
    finally:
        sys.stdout = real_stdout

    real_stdout.write(json.dumps(result, ensure_ascii=False, default=_json_default))
    real_stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
