import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agents.copilot.contracts import DiaryRecord, Query, ThemePrediction
from agents.copilot.retriever import Retriever
from agents.copilot.service import CopilotService
from agents.copilot.storage import ProtectedDiaryStore
from agents.diary_bridge.fixtures import CLARA_DEMO_ENTRY_TEXTS
from agents.extractor.contracts import (
    Agent1Output,
    EvidenceSpan,
    IndicioRisco,
    MacroTema,
    Sentimento,
    SubTemaItem,
)
from agents.orchestrator import AgentOrchestrator
from agents.orchestrator.integration import (
    ClaraDemoStore,
    answer_clara_question,
    list_clara_entries,
    process_clara_entries,
)

PATIENT_ID = "f47ac10b-58cc-4372-a567-0e02b2c3d479"
PATIENT_KEY = "patient_clara"
FIRST_ENTRY_ID = next(iter(CLARA_DEMO_ENTRY_TEXTS))
FIRST_TEXT = CLARA_DEMO_ENTRY_TEXTS[FIRST_ENTRY_ID]
QUOTE = "cansaço extremo"
RECORDED_AT = datetime(2026, 11, 20, 14, tzinfo=UTC)


class FakePrivacyClient:
    def __init__(self):
        self.calls = []

    def protect(self, **fields):
        self.calls.append(fields)
        return SimpleNamespace(
            patient_id=fields["patient_id"],
            record_id=fields.get("record_id"),
            text=fields["text"],
            title=fields.get("title"),
            representation_id="clara-representation-v1",
            detector_version="fake-detector-v1",
        )


@pytest.fixture
def integrated_demo(tmp_path, monkeypatch):
    directory = tmp_path / "privacy"
    directory.mkdir()
    (directory / "demo-patients.json").write_text(
        json.dumps({PATIENT_KEY: PATIENT_ID}), encoding="utf-8"
    )
    store = ProtectedDiaryStore(tmp_path / "analytics.sqlite3")

    def process(**kwargs):
        text = kwargs["text"]
        start = text.index(QUOTE)
        return Agent1Output(
            entry_id=kwargs["entry_id"],
            source_entry_id=kwargs["source_entry_id"],
            patient_id=kwargs["patient_id"],
            created_at=kwargs["created_at"],
            representation_id=kwargs["representation_id"],
            macro_tema_validado=MacroTema.TRABALHO,
            confianca_macro_tema=0.91,
            subtemas=[
                SubTemaItem(
                    nome="Fadiga no trabalho",
                    descricao="Relato sintético de cansaço relacionado ao trabalho.",
                    evidencias=[
                        EvidenceSpan(
                            quote_text=QUOTE,
                            start_char=start,
                            end_char=start + len(QUOTE),
                        )
                    ],
                )
            ],
            sentimento_predominante=Sentimento.PREOCUPACAO,
            score_polaridade=-0.3,
            indicio_textual_risco=IndicioRisco.NAO_IDENTIFICADO,
        )

    agent1 = Mock()
    agent1.process.side_effect = process
    copilot = CopilotService(store, Retriever(backend="bm25"))
    orchestrator = AgentOrchestrator(agent1, store, copilot)

    def classify(record, **_kwargs):
        return record.model_copy(
            update={
                "classification": ThemePrediction(
                    status="ok",
                    primary_theme="trabalho",
                    candidate_theme="trabalho",
                    candidate_score=0.91,
                    model_version="fake-classifier-v1",
                )
            }
        )

    monkeypatch.setattr("agents.orchestrator.integration.classify_record", classify)
    return directory, store, orchestrator, FakePrivacyClient()


def test_clara_fixture_is_protected_and_chat_returns_exact_wheel_evidence(integrated_demo):
    directory, store, orchestrator, privacy = integrated_demo
    entry = {
        "id": FIRST_ENTRY_ID,
        "text": FIRST_TEXT,
        "recorded_at": RECORDED_AT.isoformat(),
    }
    processed = process_clara_entries(
        [entry],
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        store=store,
        orchestrator=orchestrator,
        extract=True,
    )

    assert processed["pending"] == 0
    assert processed["records"][0]["status"] == "ready"
    record = store.list_records(Query(patient_id=PATIENT_ID, question="listar", treated=True))[0]
    assert record.original_text is None
    assert record.analysis_text == FIRST_TEXT
    assert privacy.calls[0]["text"] == FIRST_TEXT

    analysis = processed["records"][0]["analysis"]
    response = answer_clara_question(
        "O que este trecho registra?",
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        orchestrator=orchestrator,
        selected_evidence={
            "record_id": processed["records"][0]["record_id"],
            "entry_id": analysis["entry_id"],
            "representation_id": processed["records"][0]["representation_id"],
            "quote": QUOTE,
            "start_char": FIRST_TEXT.index(QUOTE),
            "end_char": FIRST_TEXT.index(QUOTE) + len(QUOTE),
        },
    )

    assert response["status"] == "ok"
    assert privacy.calls[1]["text"] == "O que este trecho registra?"
    evidence = response["evidence"][0]
    assert evidence["quote"] == QUOTE
    assert FIRST_TEXT[evidence["start_char"] : evidence["end_char"]] == evidence["quote"]
    assert evidence["record_id"] == processed["records"][0]["record_id"]
    assert evidence["entry_id"] == analysis["entry_id"]
    assert evidence["representation_id"] == processed["records"][0]["representation_id"]

    freeform = answer_clara_question(
        "O que foi relatado sobre cansaço extremo?",
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        orchestrator=orchestrator,
    )
    assert freeform["status"] == "ok"
    assert freeform["evidence"][0]["entry_id"] == analysis["entry_id"]
    assert (
        freeform["evidence"][0]["representation_id"] == processed["records"][0]["representation_id"]
    )
    assert privacy.calls[2]["text"] == "O que foi relatado sobre cansaço extremo?"


def test_mismatched_clara_text_is_blocked_before_privacy_or_models(integrated_demo):
    directory, store, orchestrator, privacy = integrated_demo
    result = process_clara_entries(
        [{"id": FIRST_ENTRY_ID, "text": "texto não catalogado"}],
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        store=store,
        orchestrator=orchestrator,
        extract=True,
    )

    assert result["records"][0]["status"] == "blocked"
    assert result["records"][0]["code"] == "demo_fixture_mismatch"
    assert privacy.calls == []
    orchestrator.agent1.process.assert_not_called()


def test_tampered_selected_evidence_abstains(integrated_demo):
    directory, store, orchestrator, privacy = integrated_demo
    processed = process_clara_entries(
        [
            {
                "id": FIRST_ENTRY_ID,
                "text": FIRST_TEXT,
                "recorded_at": RECORDED_AT.isoformat(),
            }
        ],
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        store=store,
        orchestrator=orchestrator,
        extract=True,
    )

    response = answer_clara_question(
        "Pergunta",
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        orchestrator=orchestrator,
        selected_evidence={
            "record_id": processed["records"][0]["record_id"],
            "entry_id": processed["records"][0]["analysis"]["entry_id"],
            "representation_id": processed["records"][0]["representation_id"],
            "quote": "trecho adulterado",
            "start_char": 0,
            "end_char": len("trecho adulterado"),
        },
    )

    assert response["status"] == "insufficient_evidence"
    assert response["evidence"] == []


def test_guardrail_block_of_selected_evidence_logs_no_content(integrated_demo, caplog, monkeypatch):
    directory, _store, orchestrator, privacy = integrated_demo
    processed = process_clara_entries(
        [
            {
                "id": FIRST_ENTRY_ID,
                "text": FIRST_TEXT,
                "recorded_at": RECORDED_AT.isoformat(),
            }
        ],
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        store=orchestrator.store,
        orchestrator=orchestrator,
        extract=True,
    )
    start_char = FIRST_TEXT.index(QUOTE)
    selected_evidence = {
        "record_id": processed["records"][0]["record_id"],
        "entry_id": processed["records"][0]["entry_id"],
        "representation_id": processed["records"][0]["representation_id"],
        "quote": QUOTE,
        "start_char": start_char,
        "end_char": start_char + len(QUOTE),
    }
    monkeypatch.setattr(
        "agents.orchestrator.integration.contains_forbidden_clinical_claim",
        lambda _text: True,
    )

    response = answer_clara_question(
        "Pergunta",
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        orchestrator=orchestrator,
        selected_evidence=selected_evidence,
    )

    assert response["status"] == "insufficient_evidence"
    assert response["evidence"] == []
    blocked = next(record for record in caplog.records if hasattr(record, "guardrail"))
    assert blocked.guardrail == "forbidden_clinical_claim"
    assert blocked.generation_mode == "extractive"
    assert FIRST_TEXT not in caplog.text
    assert QUOTE not in caplog.text


def test_query_rejects_another_patient_before_privacy_processing(integrated_demo):
    directory, _store, orchestrator, privacy = integrated_demo

    with pytest.raises(ValueError, match="Somente a paciente sintética Clara"):
        answer_clara_question(
            "Pergunta",
            patient_key="patient_ana",
            privacy=privacy,
            privacy_directory=directory,
            orchestrator=orchestrator,
        )

    assert privacy.calls == []


def test_list_reports_pending_entries_without_reprocessing(integrated_demo):
    directory, store, _orchestrator, _privacy = integrated_demo
    result = list_clara_entries(
        [
            {
                "id": FIRST_ENTRY_ID,
                "recorded_at": RECORDED_AT.isoformat(),
            }
        ],
        patient_key=PATIENT_KEY,
        privacy_directory=directory,
        store=store,
    )

    assert result["pending"] == 1
    assert result["records"][0]["status"] == "pending"
    assert result["records"][0]["code"] == "not_processed"


def test_query_can_retrieve_treated_diary_while_agent1_analysis_is_pending(integrated_demo):
    directory, store, orchestrator, privacy = integrated_demo
    process_result = process_clara_entries(
        [
            {
                "id": FIRST_ENTRY_ID,
                "text": FIRST_TEXT,
                "recorded_at": RECORDED_AT.isoformat(),
            }
        ],
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        store=store,
        orchestrator=orchestrator,
        extract=False,
    )
    assert process_result["records"][0]["status"] == "pending"
    assert process_result["records"][0]["code"] == "analysis_pending"

    response = answer_clara_question(
        "O que foi relatado sobre cansaço extremo?",
        patient_key=PATIENT_KEY,
        privacy=privacy,
        privacy_directory=directory,
        orchestrator=orchestrator,
    )

    assert response["status"] == "ok"
    assert response["eligible_records"] == 1
    assert len(response["evidence"]) == 1
    evidence = response["evidence"][0]
    assert evidence["quote"] == FIRST_TEXT
    assert evidence["entry_id"] is None
    assert evidence["representation_id"] == "clara-representation-v1"
    assert FIRST_TEXT[evidence["start_char"] : evidence["end_char"]] == evidence["quote"]
    assert privacy.calls[1]["text"] == "O que foi relatado sobre cansaço extremo?"


def test_clara_store_excludes_records_outside_the_fixed_catalog(tmp_path):
    store = ClaraDemoStore(tmp_path / "records.sqlite3")
    source_entry_id = "unlisted-entry"
    store.save(
        DiaryRecord(
            record_id="unlisted-record",
            source_entry_id=source_entry_id,
            patient_id=PATIENT_ID,
            recorded_at=RECORDED_AT,
            treated_text="Relato fictício sobre sono curto.",
            representation_id="unlisted-representation",
            detector_version="local-detector-v1",
            schema_version="2.0.0",
        )
    )

    records = store.list_records(Query(patient_id=PATIENT_ID, question="listar", treated=True))

    assert records == []
