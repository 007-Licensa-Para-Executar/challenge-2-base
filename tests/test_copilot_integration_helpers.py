"""Testes de caracterização das funções puras e contratos de integration_cli."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from agents.copilot import integration_cli as cli
from agents.copilot.contracts import (
    DiaryRecord,
    Evidence,
    ThemePrediction,
)
from agents.copilot.integration import IntegratedStore
from privacy.client import PrivacyError


def _fake_record(record_id: str, patient_id: str, text: str, theme: str = "trabalho", status: str = "ok"):
    now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    return DiaryRecord(
        record_id=record_id,
        patient_id=patient_id,
        recorded_at=now,
        treated_text=text,
        source_title=f"Diário {record_id}",
        representation_id=f"rep-{record_id}",
        detector_version="test",
        input_type="text",
        schema_version="2.0.0",
        classification=ThemePrediction(
            status=status,
            primary_theme=theme if status == "ok" else None,
            candidate_score=0.9 if status == "ok" else None,
            error_code=None if status == "ok" else "classification_failed",
        ),
    )


def test_trusted_patient_key_and_uuid4_validation():
    valid_uuid = str(uuid4())
    assert cli._is_uuid4(valid_uuid) is True
    assert cli._is_uuid4("00000000-0000-1000-8000-000000000000") is False
    assert cli._is_uuid4("not-a-uuid") is False
    assert cli._is_uuid4(None) is False

    assert cli._trusted_patient_key("patient_ana", None) == "patient_ana"
    assert cli._trusted_patient_key("patient_bruno", None) == "patient_bruno"
    assert cli._trusted_patient_key(valid_uuid, None) == valid_uuid

    with pytest.raises(TypeError, match="carteira autorizada"):
        cli._trusted_patient_key(123, None)
    with pytest.raises(ValueError, match="carteira autorizada"):
        cli._trusted_patient_key("patient_clara", None)
    with pytest.raises(ValueError, match="carteira autorizada"):
        cli._trusted_patient_key("00000000-0000-1000-8000-000000000000", None)


def test_period_query_and_tool_catalog_characterization():
    q_all = cli._query("pac-1", {})
    assert q_all.patient_id == "pac-1"
    assert q_all.question == "listar"
    assert q_all.start_at is None
    assert q_all.end_at is None

    for days in ("7", "14", "30", "90", 30):
        q = cli._query("pac-1", {"days": days})
        assert q.start_at is not None and q.end_at is not None
        assert (q.end_at - q.start_at).days == int(days)

    with pytest.raises(ValueError, match="Período inválido"):
        cli._query("pac-1", {"days": "999"})

    catalog = cli.dispatch("tools", {})["tools"]
    commands = [item["command"] for item in catalog]
    assert "/diarios" in commands
    assert "/temas" in commands
    assert "/resumo" in commands
    assert "/esclarecer" not in commands


def test_input_type_split_report_text_and_theme_counts():
    rec_audio = SimpleNamespace(input_type="audio")
    rec_none = SimpleNamespace(input_type=None)
    saved_audio = SimpleNamespace(output=SimpleNamespace(modalidade="audio"))
    saved_text = SimpleNamespace(output=SimpleNamespace(modalidade="texto"))

    assert cli._input_type(rec_audio, None) == "audio"
    assert cli._input_type(rec_none, saved_audio) == "audio"
    assert cli._input_type(rec_none, saved_text) == "text"
    assert cli._input_type(rec_none, None) == "text"

    assert cli._split_report_text("") == []
    assert cli._split_report_text("curto") == ["curto"]
    long_text = ("palavra " * 3000).strip()
    chunks = cli._split_report_text(long_text, max_length=1000)
    assert len(chunks) > 20
    assert all(0 < len(c) <= 1000 for c in chunks)
    no_spaces = "x" * 2500
    hard_chunks = cli._split_report_text(no_spaces, max_length=1000)
    assert [len(c) for c in hard_chunks] == [1000, 1000, 500]

    pid = str(uuid4())
    r1 = _fake_record("r1", pid, "trabalho", theme="trabalho", status="ok")
    r2 = _fake_record("r2", pid, "familia", theme="familia", status="ok")
    r3 = _fake_record("r3", pid, "falha", theme="trabalho", status="error")
    counts = cli._theme_counts([(r1, None), (r2, None), (r3, None)])
    assert sum(counts.values()) == 2


def test_summary_evidence_orders_by_frequency_deduplicates_and_limits(monkeypatch):
    pid = str(uuid4())
    r1 = _fake_record("r1", pid, "No trabalho tive reunião.")
    r2 = _fake_record("r2", pid, "No trabalho revisei o prazo.")
    r3 = _fake_record("r3", pid, "Conversei com meus avós.")

    a1 = SimpleNamespace(output=SimpleNamespace(subtemas=[SimpleNamespace(nome="Trabalho"), SimpleNamespace(nome="Prazos")]))
    a2 = SimpleNamespace(output=SimpleNamespace(subtemas=[SimpleNamespace(nome="trabalho")]))
    a3 = SimpleNamespace(output=SimpleNamespace(subtemas=[SimpleNamespace(nome="Avós")]))

    def fake_topic_evidence(record, _analysis, topic_name):
        # "Prazos" reuses the same chunk_id as r1 to verify deduplication.
        chunk_id = f"{record.record_id}:0:10" if topic_name.casefold() != "avós" else "r3:0:10"
        return [
            Evidence(
                chunk_id=chunk_id,
                record_id=record.record_id,
                patient_id=record.patient_id,
                recorded_at=record.recorded_at,
                source_title=record.source_title,
                quote=record.analysis_text,
                start_char=0,
                end_char=len(record.analysis_text),
                score=1.0,
                representation_id=record.representation_id,
            )
        ]

    monkeypatch.setattr(cli, "topic_evidence", fake_topic_evidence)
    selected = cli._summary_evidence(
        [r1, r2, r3],
        [(r1, a1), (r2, a2), (r3, a3)],
        limit=2,
    )
    assert len(selected) == 2
    assert len({item.chunk_id for item in selected}) == 2
    assert selected[0].record_id == "r2"
    assert cli._summary_evidence([], [(r1, a1)], limit=5) == []


def test_dispatch_contracts_empty_explicit_literature_privacy_reprocess_and_offline(tmp_path, monkeypatch):
    patient_id = str(uuid4())
    store = IntegratedStore(tmp_path / "analytics.sqlite3")
    rec = _fake_record("rec-1", patient_id, "No trabalho participei de uma reunião sobre metas.")
    store.save(rec)

    monkeypatch.setattr(cli, "map_patient", lambda alias, _dir: patient_id)
    monkeypatch.setattr(cli, "PrivacyClient", lambda *a, **kw: SimpleNamespace(
        protect=lambda **_: (_ for _ in ()).throw(PrivacyError("offline")),
        redact_topic=lambda _q: (_ for _ in ()).throw(PrivacyError("privacy_down")),
    ))
    monkeypatch.setattr(cli, "protect_query", lambda query, *_: query)
    monkeypatch.setattr(cli, "Client", lambda **_: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    monkeypatch.setattr(cli, "installed_models", lambda _s: (_ for _ in ()).throw(httpx.ConnectError("offline")))

    # Valência inválida e paciente não autorizado
    with pytest.raises(ValueError, match="Filtro inválido"):
        cli.dispatch("dashboard", {"patient": "patient_ana", "valence": "invalid"}, directory=tmp_path)
    with pytest.raises(ValueError, match="carteira autorizada"):
        cli.dispatch("dashboard", {"patient": "invalido"}, directory=tmp_path)

    # Literatura: limites e erro de privacidade
    with pytest.raises(ValueError, match="Pergunta fora do limite"):
        cli.dispatch("literature", {"question": "   "}, directory=tmp_path)
    with pytest.raises(ValueError, match="Pergunta fora do limite"):
        cli.dispatch("literature", {"question": "a" * 2001}, directory=tmp_path)
    lit_err = cli.dispatch("literature", {"question": "ansiedade"}, directory=tmp_path)
    assert lit_err == {
        "status": "error",
        "answer": "A proteção da consulta está indisponível.",
        "error_code": "privacy_down",
        "sources": [],
    }

    # Utilitários explícitos (short-circuit antes de protect_query)
    ajuda = cli.dispatch("chat", {"patient": "patient_ana", "question": "/ajuda"}, directory=tmp_path)
    assert ajuda["status"] == "ok" and "tools" in ajuda
    assert cli.dispatch("chat", {"patient": "patient_ana", "question": "/historico"}, directory=tmp_path) == {
        "status": "ok", "action": "historico", "answer": "",
    }
    assert cli.dispatch("chat", {"patient": "patient_ana", "question": "/limpar"}, directory=tmp_path) == {
        "status": "ok", "action": "limpar", "answer": "",
    }
    modelos = cli.dispatch("chat", {"patient": "patient_ana", "question": "/modelos"}, directory=tmp_path)
    assert modelos["status"] == "ok" and "nenhum disponível" in modelos["answer"]
    status = cli.dispatch("chat", {"patient": "patient_ana", "question": "/status"}, directory=tmp_path)
    assert status["status"] == "ok" and "API de privacidade: indisponível" in status["answer"]
    assert "Ollama: indisponível" in status["answer"]

    # Entradas vazias / sem termo
    empty_diarios = cli.dispatch("chat", {"patient": "patient_ana", "question": "/diarios"}, directory=tmp_path)
    assert empty_diarios == {"status": "clarification", "answer": "Informe o que deseja buscar nos diários."}
    empty_lit = cli.dispatch("chat", {"patient": "patient_ana", "question": "/literatura"}, directory=tmp_path)
    assert empty_lit == {"status": "clarification", "answer": "Informe o assunto da literatura."}
    with pytest.raises(ValueError):
        cli.dispatch("chat", {"patient": "patient_ana", "question": "   "}, directory=tmp_path)

    # Pergunta livre em português e evidência insuficiente
    found = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "Quando Ana falou sobre trabalho?"},
        directory=tmp_path,
    )
    assert found["status"] == "ok" and len(found["evidence"]) == 1
    missing = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "Há relatos sobre natação?"},
        directory=tmp_path,
    )
    assert missing["status"] == "insufficient_evidence" and missing["evidence"] == []

    # Topic sem evidência correspondente
    topic_miss = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "trabalho", "topic": "Trabalho", "record_id": "nope"},
        directory=tmp_path,
    )
    assert topic_miss == {
        "status": "insufficient_evidence",
        "answer": "Sem trecho nesta seleção.",
        "evidence": [],
    }

    # Reprocessamento: alvo ausente, sem confirmação e com confirmação
    reproc_missing = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "/reprocessar inexistente"},
        directory=tmp_path,
    )
    assert reproc_missing == {"status": "clarification", "answer": "Informe um diário do período selecionado."}

    reproc_ask = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "/reprocessar rec-1"},
        directory=tmp_path,
    )
    assert reproc_ask == {
        "status": "confirmation",
        "record_id": "rec-1",
        "answer": "Reprocessar o diário rec-1?",
    }

    monkeypatch.setattr(cli, "_classify", lambda record: record)
    monkeypatch.setattr(cli, "_analysis", lambda _rec, _store, _mod: None)
    reproc_ok = cli.dispatch(
        "chat",
        {"patient": "patient_ana", "question": "/reprocessar rec-1", "confirmed": True},
        directory=tmp_path,
    )
    assert reproc_ok == {"status": "ok", "answer": "Nova análise gravada."}


def test_pure_helpers_direct_report_entries_reprocess_and_topic_selection():
    from agents.copilot.integration_helpers import (
        build_period_query,
        build_report_entries,
        parse_reprocess_record_id,
        select_topic_evidence,
    )

    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    query = build_period_query("p1", {"days": "7"}, now=now)
    reports = [
        {"id": "bad", "uploadedAt": "not-a-date", "extractedText": "ignorar"},
        {"id": "old", "uploadedAt": "2026-10-01T12:00:00+00:00", "extractedText": "fora"},
        {"id": "ok", "uploadedAt": "2026-11-18T12:00:00+00:00", "fileName": "sessao.pdf", "extractedText": "Texto útil"},
    ]
    entries = build_report_entries(reports, query)
    assert len(entries) == 1
    assert entries[0]["id"] == "ok-1"
    assert entries[0]["source_title"] == "Relatório pós-consulta: sessao.pdf"
    assert entries[0]["text"] == "Texto útil"

    assert parse_reprocess_record_id("/reprocessar rec-9", {}) == "rec-9"
    assert parse_reprocess_record_id("reprocesse o diário rec_2!", {}) == "rec_2"
    assert parse_reprocess_record_id("texto livre", {"record_id": "rec-payload"}) == "rec-payload"
    assert parse_reprocess_record_id("texto livre", {}) is None

    pid = str(uuid4())
    rec = _fake_record("rec-7", pid, "Relato sobre trabalho")
    saved = SimpleNamespace(output=SimpleNamespace(entry_id="ent-7"))
    ev = Evidence(
        chunk_id="rec-7:0:21",
        record_id="rec-7",
        patient_id=pid,
        recorded_at=rec.recorded_at,
        source_title=rec.source_title,
        quote="Relato sobre trabalho",
        start_char=0,
        end_char=21,
        score=1.0,
        representation_id=rec.representation_id,
    )
    matched = select_topic_evidence(
        [(rec, saved)],
        {
            "record_id": "rec-7",
            "representation_id": rec.representation_id,
            "entry_id": "ent-7",
            "start_char": 0,
            "end_char": 21,
        },
        "Trabalho",
        evidence_fn=lambda *_: [ev],
    )
    assert matched == [ev]

