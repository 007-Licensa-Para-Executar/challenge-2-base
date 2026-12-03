"""Protected integration for the Clara synthetic demonstration."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from agents.copilot.contracts import CopilotAnswer, DiaryRecord, Evidence, Query, ThemePrediction
from agents.copilot.guardrails import contains_forbidden_clinical_claim
from agents.copilot.ingestion import classify_record
from agents.copilot.privacy_flow import map_patient, protect_query
from agents.copilot.storage import ProtectedDiaryStore
from agents.diary_bridge.fixtures import CLARA_DEMO_ENTRY_TEXTS
from agents.extractor.contracts import MacroTema
from privacy.client import PrivacyClient

from .service import AgentOrchestrator, stable_record_id

_LOGGER = logging.getLogger(__name__)


class ClaraDemoStore(ProtectedDiaryStore):
    """Restrict the UI's protected store view to Clara's fixed source IDs."""

    def list_records(self, query: Query) -> list[DiaryRecord]:
        records = super().list_records(query)
        return [
            record
            for record in records
            if record.synthetic
            and isinstance(record.source_entry_id, str)
            and record.source_entry_id in CLARA_DEMO_ENTRY_TEXTS
            and record.record_id == stable_record_id(record.patient_id, record.source_entry_id)
        ]


def list_clara_entries(
    entries: list[dict[str, Any]],
    *,
    patient_key: str,
    privacy_directory: Path,
    store: ProtectedDiaryStore,
) -> dict[str, Any]:
    """List protected analyses and pending synthetic entries without re-ingestion."""
    if patient_key != "patient_clara":
        raise ValueError("Somente a paciente sintética Clara está habilitada")
    patient_id = map_patient(patient_key, privacy_directory)
    existing_records = store.list_records(
        Query(patient_id=patient_id, question="listar", treated=True)
    )
    existing_by_id = {record.record_id: record for record in existing_records}
    results = []

    for entry in entries:
        source_entry_id = entry.get("id")
        if not isinstance(source_entry_id, str) or source_entry_id not in CLARA_DEMO_ENTRY_TEXTS:
            results.append(
                {
                    "source_entry_id": source_entry_id
                    if isinstance(source_entry_id, str)
                    else None,
                    "status": "blocked",
                    "code": "demo_fixture_mismatch",
                }
            )
            continue
        record_id = stable_record_id(patient_id, source_entry_id)
        recorded_at = _aware_datetime(entry.get("recorded_at"))
        record = existing_by_id.get(record_id)
        if record is None:
            results.append(
                {
                    "source_entry_id": source_entry_id,
                    "record_id": record_id,
                    "recorded_at": recorded_at.isoformat(),
                    "status": "pending",
                    "code": "not_processed",
                }
            )
            continue
        analysis = store.latest_analysis(patient_id, record_id)
        result: dict[str, Any] = {
            "source_entry_id": source_entry_id,
            "record_id": record.record_id,
            "recorded_at": record.recorded_at.isoformat(),
            "representation_id": record.representation_id,
            "classification": record.classification.model_dump(mode="json"),
        }
        if analysis is None:
            result.update(
                status="pending", code=record.classification.error_code or "analysis_pending"
            )
        else:
            result.update(
                status="ready",
                code="analysis_available",
                entry_id=str(analysis.entry_id),
                analysis=analysis.agent1_output.model_dump(mode="json"),
            )
        results.append(result)

    return {
        "status": "ok",
        "patient_id": patient_id,
        "records": results,
        "pending": sum(item["status"] != "ready" for item in results),
    }


def _aware_datetime(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TypeError("A data do relato deve ser ISO-8601")
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("A data do relato deve ser ISO-8601") from None
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("A data do relato precisa incluir fuso horário")
    return result.astimezone(UTC)


def process_clara_entries(
    entries: list[dict[str, Any]],
    *,
    patient_key: str,
    privacy: PrivacyClient,
    privacy_directory: Path,
    store: ProtectedDiaryStore,
    orchestrator: AgentOrchestrator,
    extract: bool = False,
    model_path: Path | None = None,
    vectorizer_path: Path | None = None,
) -> dict[str, Any]:
    """Protect and persist only the exact, fixed Clara fixtures."""
    if patient_key != "patient_clara":
        raise ValueError("Somente a paciente sintética Clara está habilitada")
    patient_id = map_patient(patient_key, privacy_directory)
    if store.version != "2.0.0" or orchestrator.store is not store:
        raise ValueError("Armazenamento protegido incompatível com o orquestrador")

    existing_records = store.list_records(
        Query(patient_id=patient_id, question="listar", treated=True)
    )
    existing_by_id = {record.record_id: record for record in existing_records}
    results = []

    for entry in entries:
        source_entry_id = entry.get("id")
        if not isinstance(source_entry_id, str):
            results.append(
                {
                    "source_entry_id": None,
                    "status": "blocked",
                    "code": "demo_fixture_mismatch",
                }
            )
            continue
        expected_text = CLARA_DEMO_ENTRY_TEXTS.get(source_entry_id)
        if expected_text is None or entry.get("text") != expected_text:
            results.append(
                {
                    "source_entry_id": source_entry_id,
                    "status": "blocked",
                    "code": "demo_fixture_mismatch",
                }
            )
            continue

        recorded_at = _aware_datetime(entry.get("recorded_at"))
        record_id = stable_record_id(patient_id, source_entry_id)
        protected = privacy.protect(
            patient_id=patient_id,
            record_id=record_id,
            text=expected_text,
            title="Diário sintético de Clara",
        )
        record = DiaryRecord(
            record_id=record_id,
            source_entry_id=source_entry_id,
            patient_id=patient_id,
            recorded_at=recorded_at,
            treated_text=protected.text,
            representation_id=protected.representation_id,
            detector_version=protected.detector_version,
            source_title="diario_demo_clara",
            classification=ThemePrediction(status="not_requested"),
            synthetic=True,
            schema_version="2.0.0",
        )
        if not record.representation_id or not record.detector_version:
            results.append(
                {
                    "source_entry_id": source_entry_id,
                    "record_id": record_id,
                    "status": "blocked",
                    "code": "invalid_representation_metadata",
                }
            )
            continue
        previous = existing_by_id.get(record_id)
        same_representation = (
            previous is not None
            and previous.representation_id == record.representation_id
            and previous.detector_version == record.detector_version
        )
        if same_representation and previous.classification.status == "ok":
            record = record.model_copy(update={"classification": previous.classification})
        else:
            record = classify_record(record, model_path=model_path, vectorizer_path=vectorizer_path)
        store.save(record)
        existing_by_id[record_id] = record

        classification: ThemePrediction = record.classification
        result: dict[str, Any] = {
            "source_entry_id": source_entry_id,
            "record_id": record.record_id,
            "recorded_at": record.recorded_at.isoformat(),
            "representation_id": record.representation_id,
            "classification": classification.model_dump(mode="json"),
        }
        if (
            classification.status != "ok"
            or classification.primary_theme is None
            or classification.abstention_reason is not None
        ):
            result.update(
                status="pending",
                code=classification.error_code or "classification_abstained",
            )
            results.append(result)
            continue

        existing_analysis = (
            store.latest_analysis(patient_id, record_id) if same_representation else None
        )
        if existing_analysis is not None:
            result.update(
                status="ready",
                code="analysis_available",
                entry_id=str(existing_analysis.entry_id),
                analysis=existing_analysis.agent1_output.model_dump(mode="json"),
            )
            results.append(result)
            continue
        if not extract:
            result.update(status="pending", code="analysis_pending")
            results.append(result)
            continue

        candidate_score = classification.candidate_score
        recorded_at = record.recorded_at
        representation_id = record.representation_id
        detector_version = record.detector_version
        if (
            isinstance(candidate_score, bool)
            or not isinstance(candidate_score, (int, float))
            or not isinstance(recorded_at, datetime)
            or not isinstance(representation_id, str)
            or not isinstance(detector_version, str)
        ):
            result.update(status="pending", code="classification_or_provenance_invalid")
            results.append(result)
            continue

        try:
            macro_tema = MacroTema(classification.primary_theme).value
            analysis = orchestrator.process_entry(
                source_entry_id=source_entry_id,
                patient_id=patient_id,
                recorded_at=recorded_at,
                treated_text=record.analysis_text,
                representation_id=representation_id,
                detector_version=detector_version,
                macro_tema=macro_tema,
                confidence=float(candidate_score),
                classification_model_version=classification.model_version,
            )
        except (httpx.HTTPError, ValueError, RuntimeError):
            result.update(status="pending", code="agent1_failed")
            results.append(result)
            continue

        result.update(
            status="ready",
            code="analysis_created",
            entry_id=str(analysis.entry_id),
            analysis=analysis.agent1_output.model_dump(mode="json"),
        )
        results.append(result)

    return {
        "status": "ok",
        "patient_id": patient_id,
        "records": results,
        "pending": sum(item["status"] != "ready" for item in results),
    }


def answer_clara_question(
    question: str,
    *,
    patient_key: str,
    privacy: PrivacyClient,
    privacy_directory: Path,
    orchestrator: AgentOrchestrator,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    generation_mode: Literal["extractive", "ollama"] = "extractive",
    selected_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Treat the question and query only the protected Clara patient scope."""
    if patient_key != "patient_clara":
        raise ValueError("Somente a paciente sintética Clara está habilitada")
    if selected_evidence is not None and generation_mode != "extractive":
        raise ValueError("Trecho selecionado exige resposta extrativa")
    patient_id = map_patient(patient_key, privacy_directory)
    protected_query = protect_query(
        Query(
            patient_id=patient_id,
            question=question,
            start_at=start_at,
            end_at=end_at,
        ),
        privacy,
        privacy_directory,
    )
    if selected_evidence is not None:
        records = orchestrator.store.list_records(protected_query)
        record_id = selected_evidence.get("record_id")
        entry_id = selected_evidence.get("entry_id")
        representation_id = selected_evidence.get("representation_id")
        quote = selected_evidence.get("quote")
        start_char = selected_evidence.get("start_char")
        end_char = selected_evidence.get("end_char")
        record = next((item for item in records if item.record_id == record_id), None)
        if (
            record is None
            or record.agent1_output is None
            or str(record.agent1_output.entry_id) != entry_id
            or record.representation_id != representation_id
            or not isinstance(start_char, int)
            or isinstance(start_char, bool)
            or not isinstance(end_char, int)
            or isinstance(end_char, bool)
            or not isinstance(quote, str)
            or record.analysis_text[start_char:end_char] != quote
            or not any(
                span.start_char == start_char
                and span.end_char == end_char
                and span.quote_text == quote
                for subtopic in record.agent1_output.subtemas
                for span in subtopic.evidencias
            )
        ):
            answer = CopilotAnswer(
                status="insufficient_evidence",
                patient_id=protected_query.patient_id,
                question=protected_query.question,
                start_at=protected_query.start_at,
                end_at=protected_query.end_at,
                answer="O trecho selecionado não corresponde a uma evidência ativa.",
                generation_mode="extractive",
                retriever="bm25",
                eligible_records=len(records),
            )
        else:
            evidence = Evidence(
                chunk_id=f"{record.evidence_key}:{start_char}:{end_char}",
                record_id=record.record_id,
                entry_id=record.agent1_output.entry_id,
                patient_id=record.patient_id,
                recorded_at=record.recorded_at,
                source_title=record.source_title,
                quote=quote,
                start_char=start_char,
                end_char=end_char,
                score=1.0,
                representation_id=record.representation_id,
            )
            text = f"Trecho citado (sem síntese por LLM): [{evidence.chunk_id}] {quote}"
            if contains_forbidden_clinical_claim(text):
                _LOGGER.warning(
                    "Resposta bloqueada por guardrail",
                    extra={
                        "guardrail": "forbidden_clinical_claim",
                        "generation_mode": "extractive",
                    },
                )
                answer = CopilotAnswer(
                    status="insufficient_evidence",
                    patient_id=protected_query.patient_id,
                    question=protected_query.question,
                    start_at=protected_query.start_at,
                    end_at=protected_query.end_at,
                    answer="O trecho não pode ser apresentado sem afirmação clínica.",
                    generation_mode="extractive",
                    retriever="bm25",
                )
            else:
                counts = dict(
                    Counter(
                        item.classification.primary_theme
                        for item in records
                        if item.classification.status == "ok"
                        and item.classification.primary_theme is not None
                    )
                )
                answer = CopilotAnswer(
                    status="ok",
                    patient_id=protected_query.patient_id,
                    question=protected_query.question,
                    start_at=protected_query.start_at,
                    end_at=protected_query.end_at,
                    answer=text,
                    evidence=[evidence],
                    eligible_records=len(records),
                    theme_counts=counts,
                    generation_mode="extractive",
                    retriever="bm25",
                )
    else:
        answer = orchestrator.answer(
            protected_query,
            generation_mode=generation_mode,
        )
    return answer.model_dump(mode="json")
