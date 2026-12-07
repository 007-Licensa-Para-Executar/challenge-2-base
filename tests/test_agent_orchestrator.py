import json
import sqlite3
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest

from agents.copilot.contracts import Query
from agents.copilot.retriever import Retriever
from agents.copilot.service import CopilotService
from agents.copilot.storage import ProtectedDiaryStore
from agents.extractor.service import Agent1Service
from agents.orchestrator import (
    AgentOrchestrator,
    adapt_agent1_output,
    stable_record_id,
    validate_treated_text,
)

PATIENT_ID = "f47ac10b-58cc-4372-a567-0e02b2c3d479"
CREATED_AT = datetime(2026, 11, 20, 14, tzinfo=UTC)
TREATED_TEXT = "Relato fictício sobre sono curto."
QUOTE = "sono curto"


@pytest.fixture
def integrated_orchestrator(tmp_path):
    response = Mock()
    response.json.return_value = {
        "message": {
            "content": json.dumps(
                {
                    "subtemas": [
                        {
                            "nome": "Sono curto",
                            "descricao": "Relato fictício sobre sono curto.",
                            "evidencias": [
                                {
                                    "quote_text": QUOTE,
                                    "start_char": TREATED_TEXT.index(QUOTE),
                                    "end_char": TREATED_TEXT.index(QUOTE) + len(QUOTE),
                                }
                            ],
                        }
                    ],
                    "sentimento_predominante": "preocupacao",
                    "score_polaridade": -0.3,
                    "indicio_textual_risco": "nao_identificado",
                }
            )
        }
    }
    response.raise_for_status.return_value = None
    client = Mock()
    client.post.return_value = response
    agent1 = Agent1Service(client=client)
    store = ProtectedDiaryStore(tmp_path / "records.sqlite3")
    copilot = CopilotService(store, Retriever(backend="bm25"))
    return AgentOrchestrator(agent1, store, copilot), client, store


def test_agent1_artifact_is_stored_separately_and_queried_from_treated_text(
    integrated_orchestrator,
):
    orchestrator, client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )

    assert analysis.record_id == stable_record_id(PATIENT_ID, "diary-entry-17")
    assert analysis.entry_id != analysis.record_id
    assert analysis.entry_id.version == 4
    assert analysis.schema_version == "1.0.0"
    assert analysis.origin == "agent1"
    assert analysis.source_entry_id == "diary-entry-17"
    assert analysis.created_at >= CREATED_AT
    assert analysis.created_at != CREATED_AT
    assert analysis.agent1_output.representation_id == "rep-v1"
    assert analysis.agent1_output.subtemas[0].evidencias[0].quote_text == QUOTE
    assert client.post.call_args.kwargs["json"]["messages"][1]["content"].find(TREATED_TEXT) >= 0

    loaded = store.list_records(
        Query(
            patient_id=PATIENT_ID,
            question="sono curto",
            treated=True,
            start_at=CREATED_AT,
            end_at=CREATED_AT,
        )
    )
    assert len(loaded) == 1
    assert loaded[0].record_id == analysis.record_id
    assert loaded[0].recorded_at == CREATED_AT
    assert loaded[0].original_text is None
    assert loaded[0].agent1_output.entry_id == analysis.entry_id
    assert store.list_analyses(PATIENT_ID, analysis.record_id) == [analysis]
    answer = orchestrator.answer(
        Query(patient_id=PATIENT_ID, question="sono curto", treated=True),
        generation_mode="extractive",
    )
    assert answer.status == "ok"
    assert answer.evidence[0].record_id == analysis.record_id
    assert answer.evidence[0].entry_id == analysis.entry_id
    assert answer.evidence[0].representation_id == "rep-v1"
    assert answer.evidence[0].quote in TREATED_TEXT


def test_record_id_is_stable_and_scoped_to_the_patient():
    first = stable_record_id(PATIENT_ID, "diary-entry-17")
    assert first == stable_record_id(PATIENT_ID, "diary-entry-17")
    assert first != stable_record_id("123e4567-e89b-42d3-a456-426614174000", "diary-entry-17")


def test_reprocessing_adds_analysis_revision_without_duplicating_diary(
    integrated_orchestrator,
):
    orchestrator, _client, store = integrated_orchestrator
    first = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    second = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v2",
        detector_version="local-rules-v2",
        macro_tema="saude_sono",
        confidence=0.91,
        source_version="r1",
    )

    records = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))
    analyses = store.list_analyses(PATIENT_ID, first.record_id)
    assert len(records) == 1
    assert records[0].record_id == first.record_id == second.record_id
    assert records[0].recorded_at == CREATED_AT
    assert records[0].representation_id == "rep-v2"
    assert first.entry_id != second.entry_id
    assert [item.representation_id for item in analyses] == ["rep-v1", "rep-v2"]
    assert store.latest_analysis(PATIENT_ID, first.record_id) == second


def test_source_version_is_preserved_and_mismatches_are_rejected(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
        source_version="r1",
    )
    assert analysis.source_version == "r1"
    assert analysis.agent1_output.source_version == "r1"
    record = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]

    with pytest.raises(ValueError, match="Versão de origem"):
        adapt_agent1_output(
            record,
            analysis.agent1_output.model_copy(update={"source_version": "r2"}),
        )


def test_new_pending_representation_does_not_reuse_stale_analysis(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    existing = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]
    pending = existing.model_copy(
        update={
            "agent1_output": None,
            "representation_id": "rep-v2",
            "detector_version": "local-rules-v2",
        }
    )
    store.save(pending)

    current = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]
    assert current.representation_id == "rep-v2"
    assert current.agent1_output is None
    assert store.latest_analysis(PATIENT_ID, analysis.record_id) is None
    assert store.list_analyses(PATIENT_ID, analysis.record_id) == [analysis]


def test_analysis_read_rejects_divergent_storage_metadata(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE protected_diary_analyses SET representation_id=? "
            "WHERE patient_id=? AND record_id=? AND entry_id=?",
            ("rep-corrompida", PATIENT_ID, analysis.record_id, str(analysis.entry_id)),
        )

    with pytest.raises(ValueError, match="Metadados de StoredAnalysis inconsistentes"):
        store.list_analyses(PATIENT_ID, analysis.record_id)


def test_analysis_write_rejects_divergent_source_version(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )

    with pytest.raises(ValueError, match="StoredAnalysis incompatível com o DiaryRecord"):
        store.save_analysis(analysis.model_copy(update={"source_version": "r1"}))


def test_legacy_protected_records_backfill_representation_index(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    record = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]
    record = record.model_copy(update={"agent1_output": None})

    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TABLE protected_diary_analyses")
        connection.execute("DROP TABLE protected_diary_representations")

    store.save(record)

    current = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]
    assert current.representation_id == "rep-v1"
    assert current.agent1_output is None
    assert store.latest_analysis(PATIENT_ID, analysis.record_id) is None


def test_latest_analysis_rejects_corrupted_current_representation(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    with sqlite3.connect(store.db_path) as connection:
        connection.execute(
            "UPDATE protected_diary_representations SET treated_text=? "
            "WHERE patient_id=? AND record_id=? AND representation_id=?",
            ("texto divergente", PATIENT_ID, analysis.record_id, "rep-v1"),
        )

    with pytest.raises(ValueError, match="Representação ativa do DiaryRecord inconsistente"):
        store.latest_analysis(PATIENT_ID, analysis.record_id)


def test_treated_text_enforces_both_character_and_utf8_byte_limits():
    assert validate_treated_text("á" * 1200) == "á" * 1200
    with pytest.raises(ValueError, match="limite de entrada"):
        validate_treated_text("á" * 1201)


def test_missing_evidence_in_requested_recorded_at_window_is_insufficient(
    integrated_orchestrator,
):
    orchestrator, _client, _store = integrated_orchestrator
    orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )

    answer = orchestrator.answer(
        Query(
            patient_id=PATIENT_ID,
            question="sono curto",
            treated=True,
            start_at=CREATED_AT + timedelta(days=1),
        )
    )
    assert answer.status == "insufficient_evidence"
    assert answer.evidence == []


def test_original_question_and_unverified_entries_are_blocked(integrated_orchestrator):
    orchestrator, client, _store = integrated_orchestrator

    with pytest.raises(ValueError, match="pergunta precisa ser tratada"):
        orchestrator.answer(Query(patient_id=PATIENT_ID, question="nome próprio"))

    with pytest.raises(ValueError, match="catálogo de fixtures sintéticas"):
        orchestrator.process_entry(
            source_entry_id="diary-entry-17",
            patient_id=PATIENT_ID,
            recorded_at=CREATED_AT,
            treated_text="Texto não sintético fornecido pelo chamador.",
            representation_id="rep-v1",
            detector_version="local-rules-v1",
            macro_tema="saude_sono",
            confidence=0.91,
        )
    client.post.assert_not_called()


def test_naive_dates_and_oversized_treated_text_fail_before_model_call(
    integrated_orchestrator,
):
    orchestrator, client, _store = integrated_orchestrator
    base = {
        "source_entry_id": "diary-entry-17",
        "patient_id": PATIENT_ID,
        "recorded_at": CREATED_AT,
        "treated_text": TREATED_TEXT,
        "representation_id": "rep-v1",
        "detector_version": "local-rules-v1",
        "macro_tema": "saude_sono",
        "confidence": 0.91,
    }

    with pytest.raises(ValueError, match="fuso horário"):
        orchestrator.process_entry(**{**base, "recorded_at": datetime(2026, 11, 20, 14)})
    with pytest.raises(ValueError, match="limite de entrada"):
        orchestrator.process_entry(**{**base, "treated_text": "á" * 1201})
    client.post.assert_not_called()


def test_adapter_rejects_output_with_wrong_representation(integrated_orchestrator):
    orchestrator, _client, store = integrated_orchestrator
    analysis = orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    record = store.list_records(Query(patient_id=PATIENT_ID, question="sono", treated=True))[0]
    assert record.representation_id == "rep-v1"
    with pytest.raises(ValueError, match="representação tratada informada"):
        adapt_agent1_output(
            record,
            analysis.agent1_output.model_copy(update={"representation_id": "rep-v2"}),
        )


def test_langgraph_routes_to_tools_and_logs_only_safe_step_names(integrated_orchestrator, caplog):
    caplog.set_level("INFO", logger="agents.orchestrator.service")
    orchestrator, _client, _store = integrated_orchestrator
    orchestrator.process_entry(
        source_entry_id="diary-entry-17",
        patient_id=PATIENT_ID,
        recorded_at=CREATED_AT,
        treated_text=TREATED_TEXT,
        representation_id="rep-v1",
        detector_version="local-rules-v1",
        macro_tema="saude_sono",
        confidence=0.91,
    )
    orchestrator.answer(
        Query(patient_id=PATIENT_ID, question=QUOTE, treated=True),
        generation_mode="extractive",
    )

    steps = {record.step for record in caplog.records if hasattr(record, "step")}
    assert steps == {"agent1", "agent2"}
    assert TREATED_TEXT not in caplog.text


def test_agent1_tool_failure_propagates_without_success_shaped_analysis(
    integrated_orchestrator, caplog
):
    orchestrator, client, store = integrated_orchestrator
    client.post.side_effect = httpx.ConnectError(f"unavailable: {TREATED_TEXT}")

    with pytest.raises(httpx.ConnectError):
        orchestrator.process_entry(
            source_entry_id="diary-entry-17",
            patient_id=PATIENT_ID,
            recorded_at=CREATED_AT,
            treated_text=TREATED_TEXT,
            representation_id="rep-v1",
            detector_version="local-rules-v1",
            macro_tema="saude_sono",
            confidence=0.91,
        )

    record_id = stable_record_id(PATIENT_ID, "diary-entry-17")
    assert store.latest_analysis(PATIENT_ID, record_id) is None
    failure = next(record for record in caplog.records if record.levelname == "WARNING")
    assert failure.operation == "process_entry"
    assert failure.error_type == "ConnectError"
    assert TREATED_TEXT not in caplog.text


def test_agent2_tool_failure_propagates_without_logging_the_question(
    integrated_orchestrator, caplog, monkeypatch
):
    orchestrator, client, _store = integrated_orchestrator
    monkeypatch.setattr(
        orchestrator.copilot,
        "answer",
        Mock(side_effect=ValueError(f"invalid query: {TREATED_TEXT}")),
    )

    with pytest.raises(ValueError):
        orchestrator.answer(
            Query(patient_id=PATIENT_ID, question=TREATED_TEXT, treated=True),
            generation_mode="extractive",
        )

    failure = next(record for record in caplog.records if record.levelname == "WARNING")
    assert failure.operation == "answer"
    assert failure.error_type == "ValueError"
    assert TREATED_TEXT not in caplog.text
    client.post.assert_not_called()


@pytest.mark.parametrize("operation", ["agent1", "agent2"])
def test_invalid_tool_result_is_not_returned_as_success(
    integrated_orchestrator, monkeypatch, operation
):
    orchestrator, _client, _store = integrated_orchestrator
    tool = Mock(invoke=Mock(return_value={"status": "ok"}))
    if operation == "agent1":
        monkeypatch.setattr(orchestrator, "_agent1_tool", tool)
        with pytest.raises(TypeError, match="artefato inválido"):
            orchestrator.process_entry(
                source_entry_id="diary-entry-17",
                patient_id=PATIENT_ID,
                recorded_at=CREATED_AT,
                treated_text=TREATED_TEXT,
                representation_id="rep-v1",
                detector_version="local-rules-v1",
                macro_tema="saude_sono",
                confidence=0.91,
            )
    else:
        monkeypatch.setattr(orchestrator, "_agent2_tool", tool)
        with pytest.raises(TypeError, match="resposta inválida"):
            orchestrator.answer(
                Query(patient_id=PATIENT_ID, question=QUOTE, treated=True),
                generation_mode="extractive",
            )
