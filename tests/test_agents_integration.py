import json
import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from agents.copilot import integration_cli as cli
from agents.copilot.contracts import DiaryRecord, Query, ThemePrediction
from agents.copilot.integration import IntegratedStore, StoredAnalysis, validate_analysis
from agents.extractor.contracts import Agent1Output, MacroTema


def test_wheel_chat_and_revision_share_exact_stored_evidence(tmp_path, monkeypatch):
    patient_id = str(uuid4())
    unrelated = str(uuid4())
    literal = "cuidei dos avós"
    treated = "🙂 Hoje cuidei dos avós."
    start = treated.index(literal)
    record = DiaryRecord(
        patient_id=patient_id, record_id="ref1", recorded_at=datetime.now(UTC),
        treated_text=treated, representation_id="rep1", detector_version="test",
        schema_version="2.0.0",
        classification=ThemePrediction(status="ok", primary_theme="familia", candidate_score=0.8),
    )
    output = Agent1Output(
        patient_id=patient_id, macro_tema_validado="familia", confianca_macro_tema=0.8,
        subtemas=[{
            "nome": "Avós", "descricao": "Cuidado com os avós",
            "evidencias": [{"quote_text": literal, "start_char": start,
                           "end_char": start + len(literal)}],
        }],
        sentimento_predominante="calma", score_polaridade=0.1,
        indicio_textual_risco="nao_identificado",
    )
    store = IntegratedStore(tmp_path / "analytics.sqlite3")
    store.save(record)
    store.publish(record, output)
    newer = output.model_copy(update={"entry_id": uuid4()})
    store.publish(record, newer)
    monkeypatch.setattr(cli, "map_patient", lambda alias, _directory: (
        patient_id if alias == "patient_ana" else unrelated
    ))
    monkeypatch.setattr(cli, "PrivacyClient", lambda *_: object())
    monkeypatch.setattr(cli, "protect_query", lambda query, *_: query)
    dash = cli.dispatch("dashboard", {"patient": "patient_ana"}, directory=tmp_path)
    vinculos = next(theme for theme in dash["wheel"]["macrotemas"] if theme["macro_tema"] == "vinculos")
    assert vinculos["subtemas"][0]["nome"] == "Avós"
    assert len(dash["entries"]) == 1
    json.dumps(dash, ensure_ascii=False)
    payload = {
        "patient": "patient_ana", "question": "Mostre o trecho", "topic": "Avós",
        "record_id": "ref1", "representation_id": "rep1", "entry_id": str(newer.entry_id),
        "start_char": start, "end_char": start + len(literal),
    }
    answer = cli.dispatch("chat", payload, directory=tmp_path)
    assert answer["evidence"][0]["quote"] == literal
    assert answer["evidence"][0]["entry_id"] == str(newer.entry_id)
    assert answer["evidence"][0]["representation_id"] == "rep1"
    assert cli.dispatch(
        "chat", {**payload, "patient": "patient_bruno"}, directory=tmp_path,
    )["status"] == "insufficient_evidence"
    assert cli.dispatch(
        "chat", {**payload, "representation_id": "stale"}, directory=tmp_path,
    )["status"] == "insufficient_evidence"
    assert cli.dispatch(
        "chat", {**payload, "entry_id": str(output.entry_id)}, directory=tmp_path,
    )["status"] == "insufficient_evidence"
    summary = cli.dispatch("chat", {
        "patient": "patient_ana", "question": "Quais são as principais queixas de Ana?",
    }, directory=tmp_path)
    assert summary["status"] == "ok"
    assert [item["quote"] for item in summary["evidence"]] == [literal]
    assert "1 de 1" in summary["answer"]
    assert summary["theme_counts"] == {"vinculos": 1}
    other_summary = cli.dispatch("chat", {
        "patient": "patient_bruno", "question": "Quais são as principais queixas de Ana?",
    }, directory=tmp_path)
    assert other_summary["status"] == "clarification"
    recent_concerns = {"question": "Quais são os pontos de dor recentes da Ana?"}
    assert cli.dispatch(
        "chat", {**recent_concerns, "patient": "patient_ana"}, directory=tmp_path,
    )["evidence"][0]["quote"] == literal
    assert cli.dispatch(
        "chat", {**recent_concerns, "patient": "patient_bruno"}, directory=tmp_path,
    )["status"] == "clarification"
    command = {"patient": "patient_ana", "question": "/reprocessar ref1"}
    assert cli.dispatch("chat", command, directory=tmp_path)["status"] == "confirmation"
    natural_reprocess = {**command, "question": "Reprocesse o diário ref1.", "confirmed": True}
    assert cli.dispatch("chat", natural_reprocess, directory=tmp_path)["status"] == "confirmation"
    natural_query = {**command, "question": "Nos diários, o que foi escrito sobre os avós?"}
    natural_result = cli.dispatch("chat", natural_query, directory=tmp_path)
    assert natural_result["status"] == "ok"
    assert natural_result["evidence"][0]["record_id"] == "ref1"
    outside = {**command, "question": "Consulte os diários do Bruno."}
    assert cli.dispatch("chat", outside, directory=tmp_path)["status"] == "clarification"
    replacement = output.model_copy(update={
        "entry_id": uuid4(), "macro_tema_validado": MacroTema.VINCULOS,
    })
    prediction = ThemePrediction(
        status="ok", primary_theme="vinculos", candidate_score=0.8, model_version="six-themes",
    )
    monkeypatch.setattr(
        cli, "_classify", lambda old: old.model_copy(update={"classification": prediction}),
    )

    def extraction_failure(*_args, **_kwargs):
        raise ValueError("Saída inválida")

    monkeypatch.setattr(cli, "_extract_subtopics", extraction_failure)
    assert cli.dispatch(
        "chat", {**command, "confirmed": True}, directory=tmp_path,
    )["status"] == "error"
    old_record, old_analysis = store.analyses(Query(patient_id=patient_id, question="listar"))[0]
    assert old_record.classification.primary_theme == "familia"
    assert old_analysis.output == newer

    with pytest.raises(sqlite3.IntegrityError):
        store.publish(
            old_record.model_copy(update={"classification": prediction}),
            replacement.model_copy(update={"entry_id": newer.entry_id}),
        )
    assert store.analyses(Query(patient_id=patient_id, question="listar"))[0] == (
        old_record, old_analysis,
    )

    def extract(treated_record, _args, modalidade):
        assert treated_record.original_text is None
        assert treated_record.analysis_text == treated
        assert modalidade == "texto"
        assert treated_record.classification == prediction
        return replacement

    monkeypatch.setattr(cli, "_extract_subtopics", extract)
    assert cli.dispatch(
        "chat", {**command, "confirmed": True}, directory=tmp_path,
    )["status"] == "ok"
    updated_record, updated_analysis = store.analyses(Query(patient_id=patient_id, question="listar"))[0]
    assert updated_record.classification == updated_analysis.classification == prediction
    assert updated_analysis.output == replacement
    assert updated_analysis.version == "1.0.0"
    earlier = record.model_copy(update={
        "record_id": "ref0", "recorded_at": record.recorded_at - timedelta(days=8),
    })
    store.save(earlier)
    store.publish(earlier, output.model_copy(update={"entry_id": uuid4(), "score_polaridade": -0.6}))
    current = cli.dispatch("dashboard", {"patient": "patient_ana", "days": "7"}, directory=tmp_path)
    assert current["totalEntriesAllPeriods"] == 2
    assert [entry["id"] for entry in current["entries"]] == ["ref1"]
    assert "Avós" in current["longitudinal"]["subtemas_persistentes"]
    counts = cli.dispatch("chat", {
        "patient": "patient_ana", "question": "/temas",
    }, directory=tmp_path)
    assert counts["theme_counts"] == {"vinculos": 2}
    all_periods = cli.dispatch("dashboard", {"patient": "patient_ana"}, directory=tmp_path)
    vinculos = next(t for t in all_periods["wheel"]["macrotemas"] if t["macro_tema"] == "vinculos")
    assert vinculos["subtemas"][0]["mencoes"] == 2
    filtered = cli.dispatch(
        "dashboard", {"patient": "patient_ana", "valence": "negative"}, directory=tmp_path,
    )
    assert [entry["id"] for entry in filtered["entries"]] == ["ref0"]

    edited = cli.dispatch("presentation", {
        "patient": "patient_ana", "action": "annotate_subtopic",
        "macroTema": "vinculos", "originalName": "Avós", "displayName": "Família",
    }, directory=tmp_path)
    assert edited["annotations"][0]["display_name"] == "Família"
    assert edited["entries"][0]["agent1"]["subtemas"][0]["nome"] == "Avós"
    report = cli.dispatch("presentation", {
        "patient": "patient_ana", "action": "add_report", "fileName": "demo.txt",
        "fileSize": 42,
    }, directory=tmp_path)["reports"][0]
    cli.dispatch("presentation", {
        "patient": "patient_bruno", "action": "remove_report", "reportId": report["id"],
    }, directory=tmp_path)
    assert store.presentation(patient_id)["reports"] == [report]
    assert store.presentation(unrelated) == {"reports": [], "annotations": []}
    cli.dispatch("presentation", {
        "patient": "patient_ana", "action": "remove_report", "reportId": report["id"],
    }, directory=tmp_path)
    assert store.presentation(patient_id)["reports"] == []

    with pytest.raises(ValueError):
        validate_analysis(record, StoredAnalysis(
            record_id="ref1", representation_id="wrong", output=output,
        ))


def test_catalogue_lists_only_callable_slash_commands():
    assert cli._route("Conte os temas registrados neste período.") == "temas"
    commands = cli.dispatch("tools", {})["tools"]
    assert {item["command"] for item in commands} == {
        "/diarios", "/temas", "/literatura", "/reprocessar",
        "/ajuda", "/status", "/modelos", "/historico", "/limpar", "/resumo",
    }
    for item in commands:
        command = item["command"]
        assert item["description"]
        assert cli._route(command) == command.removeprefix("/")


@pytest.mark.parametrize(("text", "tool"), [
    ("Mostre os comandos.", "ajuda"),
    ("Como está o status do Ollama?", "status"),
    ("Quais modelos locais estão instalados?", "modelos"),
    ("Mostre o histórico deste paciente.", "historico"),
    ("Mostre a contagem por tema neste período.", "temas"),
    ("Busque nos diários sobre os avós.", "diarios"),
    ("Nos diários, o que foi escrito sobre os avós?", "diarios"),
    ("Procure artigos sobre agentes conversacionais.", "literatura"),
    ("Reprocesse o diário ana_07.", "reprocessar"),
    ("Limpe a conversa e abra o histórico.", "esclarecer"),
    ("Quais queixas são mais recorrentes?", "resumo"),
    ("Quais assuntos aparecem com mais frequência?", "temas"),
    ("O que se repete nos relatos?", "temas"),
    ("O que você pode fazer?", "ajuda"),
])
def test_common_natural_commands_are_resolved_without_a_model(text, tool, monkeypatch):
    def unexpected_model_call(**_kwargs):
        pytest.fail("Comando conhecido deve funcionar com o roteador indisponível")

    monkeypatch.setattr(cli, "Client", unexpected_model_call)
    assert cli._route(text) == tool


def test_patient_history_preserves_pending_audio_without_exposing_analysis(tmp_path, monkeypatch):
    patient_id = str(uuid4())
    treated = "Cuidei dos meus avós, contato [EMAIL]."
    timestamp = datetime.now(UTC)
    monkeypatch.setattr(cli, "map_patient", lambda *_: patient_id)
    monkeypatch.setattr(cli, "PrivacyClient", lambda *_: object())

    def protect(record, _client, _directory):
        return DiaryRecord(
            patient_id=patient_id, record_id=record.record_id, recorded_at=record.recorded_at,
            input_type=record.input_type, treated_text=treated, representation_id="representation",
            detector_version="test", schema_version="2.0.0",
        )

    def classify(record):
        assert record.analysis_text == treated
        assert record.original_text is None
        return record.model_copy(update={
            "classification": ThemePrediction(status="error", error_code="model_unavailable"),
        })

    monkeypatch.setattr(cli, "protect_diary", protect)
    monkeypatch.setattr(cli, "_classify", classify)
    result = cli.dispatch("ingest", {
        "patient": "patient_ana", "record_id": "voice", "recorded_at": timestamp,
        "text": "Cuidei dos meus avós, contato pessoa@example.com.", "audio": True,
    }, directory=tmp_path)
    assert result["analysis_error"] == "model_unavailable"
    assert cli.dispatch("diary-list", {"patient": "patient_ana"}, directory=tmp_path) == {
        "entries": [{
            "id": "voice", "text": treated,
            "created_at": int(timestamp.timestamp() * 1000), "input_type": "audio",
        }],
    }


def test_hosted_patient_scope_accepts_uuid4_and_rejects_arbitrary_aliases():
    patient_id = str(uuid4())
    assert cli._trusted_patient_key(patient_id, None) == patient_id
    with pytest.raises(ValueError, match="carteira autorizada"):
        cli._trusted_patient_key("patient_from_request", None)


def test_hosted_deferred_ingest_persists_before_analysis_and_recovery_marks_failure(
    tmp_path, monkeypatch,
):
    patient_id = str(uuid4())
    timestamp = datetime.now(UTC)
    treated = "Hoje organizei as tarefas e fiquei cansada."
    monkeypatch.setenv("DIARY_HOSTED_DEMO", "1")
    monkeypatch.setattr(cli, "map_patient", lambda *_: patient_id)
    monkeypatch.setattr(cli, "PrivacyClient", lambda *_: object())

    def protect(record, _client, _directory):
        return DiaryRecord(
            patient_id=patient_id, record_id=record.record_id, recorded_at=record.recorded_at,
            input_type=record.input_type, treated_text=treated, representation_id="rep-hosted",
            detector_version="test", schema_version="2.0.0",
        )

    classify_calls = []

    def classify(record):
        classify_calls.append(record.record_id)
        return record.model_copy(update={
            "classification": ThemePrediction(status="error", error_code="model_unavailable"),
        })

    monkeypatch.setattr(cli, "protect_diary", protect)
    monkeypatch.setattr(cli, "_classify", classify)
    result = cli.dispatch("ingest", {
        "patient": "patient_ana", "record_id": "hosted-retry",
        "recorded_at": timestamp, "text": "Original user text.",
        "defer_analysis": True,
    }, directory=tmp_path)

    assert result["analysis_status"] == "pending"
    assert classify_calls == []
    store = IntegratedStore(tmp_path / "analytics.sqlite3")
    saved = store.list_records(Query(patient_id=patient_id, question="listar"))
    assert len(saved) == 1
    assert saved[0].analysis_text == treated
    assert saved[0].original_text is None

    recovered = cli.dispatch("analyze-pending", {"patient": "patient_ana"}, directory=tmp_path)
    assert recovered["failures"] == {"hosted-retry": "model_unavailable"}
    assert store.get_analysis_status(saved[0]) == {
        "status": "failed", "error_code": "model_unavailable",
    }
    dashboard = cli.dispatch("dashboard", {"patient": "patient_ana"}, directory=tmp_path)
    assert dashboard["entries"][0]["analysis_status"] == "failed"
    assert dashboard["entries"][0]["analysis_error"] == "model_unavailable"


def test_hosted_idempotency_retry_keeps_one_record_and_original_timestamp(tmp_path, monkeypatch):
    patient_id = str(uuid4())
    first_timestamp = datetime.now(UTC)
    monkeypatch.setenv("DIARY_HOSTED_DEMO", "1")
    monkeypatch.setattr(cli, "map_patient", lambda *_: patient_id)
    monkeypatch.setattr(cli, "PrivacyClient", lambda *_: object())

    def protect(record, _client, _directory):
        return DiaryRecord(
            patient_id=patient_id, record_id=record.record_id, recorded_at=record.recorded_at,
            input_type=record.input_type, treated_text="Texto protegido persistido.",
            representation_id="stable-representation", detector_version="test",
            schema_version="2.0.0",
        )

    monkeypatch.setattr(cli, "protect_diary", protect)
    base = {
        "patient": "patient_ana", "record_id": "retryable-record",
        "text": "O mesmo conteúdo.", "defer_analysis": True,
    }
    first = cli.dispatch("ingest", {**base, "recorded_at": first_timestamp}, directory=tmp_path)
    second = cli.dispatch(
        "ingest", {**base, "recorded_at": datetime.now(UTC)}, directory=tmp_path,
    )

    assert first["record_id"] == second["record_id"] == "retryable-record"
    assert second["recorded_at"] == first_timestamp.isoformat()
    store = IntegratedStore(tmp_path / "analytics.sqlite3")
    records = store.list_records(Query(patient_id=patient_id, question="listar"))
    assert len(records) == 1
    assert records[0].recorded_at == first_timestamp


def test_ollama_tunnel_stays_on_loopback(monkeypatch):
    monkeypatch.delenv("COPILOT_OLLAMA_PORT", raising=False)
    assert cli._ollama_host() == "http://127.0.0.1:11434"
    monkeypatch.setenv("COPILOT_OLLAMA_PORT", "11435")
    assert cli._ollama_host() == "http://127.0.0.1:11435"
    monkeypatch.setenv("COPILOT_OLLAMA_PORT", "65536")
    with pytest.raises(ValueError):
        cli._ollama_host()
