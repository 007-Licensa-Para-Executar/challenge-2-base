"""Orquestração mínima do fluxo tratado Agente 1 -> Agente 2."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import UUID4, TypeAdapter

from agents.copilot.contracts import (
    CopilotAnswer,
    DiaryRecord,
    Query,
    StoredAnalysis,
    ThemePrediction,
)
from agents.copilot.service import CopilotService
from agents.copilot.storage import ProtectedDiaryStore
from agents.diary_bridge.fixtures import SYNTHETIC_FIXTURES
from agents.extractor.contracts import MAX_INPUT_BYTES, MAX_INPUT_CHARS, Agent1Output, MacroTema
from agents.extractor.service import Agent1Service

_SOURCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_SOURCE_VERSION_PATTERN = re.compile(r"^(w|r[1-9][0-9]*)$")
_REPRESENTATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def stable_record_id(patient_id: str, source_entry_id: str) -> str:
    """Derive a stable diary ID; each Agent 1 execution receives a new entry ID."""
    normalized_patient_id = str(TypeAdapter(UUID4).validate_python(patient_id))
    if not isinstance(source_entry_id, str) or not _SOURCE_ID_PATTERN.fullmatch(source_entry_id):
        raise ValueError("Identificador de origem inválido")
    return str(uuid5(NAMESPACE_URL, f"diary-record:{normalized_patient_id}:{source_entry_id}"))


def validate_treated_text(treated_text: str) -> str:
    if not isinstance(treated_text, str) or not treated_text.strip():
        raise ValueError("A representação tratada não pode ser vazia")
    if len(treated_text) > MAX_INPUT_CHARS or len(treated_text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError("A representação tratada excede o limite de entrada")
    return treated_text


def adapt_agent1_output(
    record: DiaryRecord,
    output: Agent1Output,
) -> StoredAnalysis:
    """Bind one Agent 1 execution to its protected diary and representation."""
    if record.schema_version != "2.0.0" or record.original_text is not None:
        raise ValueError("O adaptador exige um DiaryRecord protegido")
    treated_text = validate_treated_text(record.analysis_text)
    if not record.representation_id or not record.detector_version:
        raise ValueError("Proveniência da representação tratada ausente")
    if output.representation_id != record.representation_id:
        raise ValueError("O artefato não pertence à representação tratada informada")
    if output.source_entry_id != record.source_entry_id:
        raise ValueError("Identificador da entrada diverge do registro protegido")
    if record.source_version is not None and output.source_version != record.source_version:
        raise ValueError("Versão de origem do artefato diverge do registro protegido")
    if output.patient_id != record.patient_id:
        raise ValueError("Paciente do artefato diverge do registro protegido")
    if output.created_at.tzinfo is None or output.created_at.utcoffset() is None:
        raise ValueError("created_at da execução precisa incluir fuso horário")
    if any(
        evidence.end_char <= evidence.start_char
        or evidence.end_char > len(treated_text)
        or treated_text[evidence.start_char : evidence.end_char] != evidence.quote_text
        for subtopic in output.subtemas
        for evidence in subtopic.evidencias
    ):
        raise ValueError("Evidência do Agente 1 não corresponde à representação tratada")

    return StoredAnalysis(
        record_id=record.record_id,
        patient_id=record.patient_id,
        entry_id=output.entry_id,
        source_entry_id=record.source_entry_id,
        source_version=record.source_version,
        representation_id=record.representation_id,
        detector_version=record.detector_version,
        created_at=output.created_at,
        agent1_output=output,
        synthetic=record.synthetic,
    )


class AgentOrchestrator:
    """Coordinates the current two LLM agents without accepting original text."""

    def __init__(
        self,
        agent1: Agent1Service,
        store: ProtectedDiaryStore,
        copilot: CopilotService,
    ) -> None:
        if store.version != "2.0.0":
            raise ValueError("O orquestrador exige armazenamento de representações protegidas")
        if copilot.store is not store:
            raise ValueError("O Agente 2 deve consultar o mesmo armazenamento protegido")
        self.agent1 = agent1
        self.store = store
        self.copilot = copilot

    def process_entry(
        self,
        *,
        source_entry_id: str,
        patient_id: str,
        recorded_at: datetime,
        treated_text: str,
        representation_id: str,
        detector_version: str,
        macro_tema: str,
        confidence: float,
        source_version: str | None = None,
        classification_model_version: str | None = None,
        modalidade: Literal["texto", "audio", "foto"] = "texto",
        audio_segments: list[dict[str, Any]] | None = None,
    ) -> StoredAnalysis:
        """Analyze and persist a treated entry."""
        if not isinstance(recorded_at, datetime) or (
            recorded_at.tzinfo is None or recorded_at.utcoffset() is None
        ):
            raise ValueError("recorded_at precisa incluir fuso horário")
        normalized_patient_id = str(TypeAdapter(UUID4).validate_python(patient_id))
        validate_treated_text(treated_text)
        if not isinstance(representation_id, str) or not _REPRESENTATION_ID_PATTERN.fullmatch(
            representation_id
        ):
            raise ValueError("Identificador da representação inválido")
        if (
            not isinstance(detector_version, str)
            or not detector_version
            or len(detector_version) > 512
        ):
            raise ValueError("Versão do detector inválida")
        if source_version is not None and (
            not isinstance(source_version, str)
            or not _SOURCE_VERSION_PATTERN.fullmatch(source_version)
        ):
            raise ValueError("Versão da entrada de origem inválida")
        is_synthetic_fixture = treated_text in SYNTHETIC_FIXTURES
        if not is_synthetic_fixture:
            raise ValueError("Texto não consta no catálogo de fixtures sintéticas")
        MacroTema(macro_tema)
        if modalidade not in {"texto", "audio", "foto"}:
            raise ValueError("Modalidade inválida")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise TypeError("Confiança precisa ser numérica")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("Confiança fora do intervalo permitido")
        record_id = stable_record_id(normalized_patient_id, source_entry_id)
        record = DiaryRecord(
            record_id=record_id,
            source_entry_id=source_entry_id,
            source_version=source_version,
            patient_id=normalized_patient_id,
            recorded_at=recorded_at,
            treated_text=treated_text,
            representation_id=representation_id,
            detector_version=detector_version,
            source_title="registro_diario_tratado",
            classification=ThemePrediction(
                status="ok",
                primary_theme=macro_tema,
                candidate_theme=macro_tema,
                candidate_score=confidence,
                model_version=classification_model_version,
            ),
            synthetic=is_synthetic_fixture,
            schema_version="2.0.0",
        )
        self.store.save(record)
        entry_id = uuid4()
        execution_time = datetime.now(UTC)

        output = self.agent1.process(
            patient_id=normalized_patient_id,
            text=treated_text,
            macro_tema=macro_tema,
            confidence=confidence,
            modalidade=modalidade,
            audio_segments=audio_segments,
            entry_id=entry_id,
            source_entry_id=source_entry_id,
            source_version=source_version,
            created_at=execution_time,
            representation_id=representation_id,
        )
        analysis = adapt_agent1_output(record, output)
        self.store.save_analysis(analysis)
        return analysis

    def answer(
        self,
        query: Query,
        generation_mode: Literal["ollama", "extractive"] = "extractive",
        top_k: int = 3,
    ) -> CopilotAnswer:
        """Query only a pseudonymized patient scope and treated question."""
        if not query.treated:
            raise ValueError("A pergunta precisa ser tratada antes da consulta")
        patient_id = str(TypeAdapter(UUID4).validate_python(query.patient_id))
        return self.copilot.answer(
            query.model_copy(update={"patient_id": patient_id}),
            generation_mode=generation_mode,
            top_k=top_k,
        )
