"""Testes do roteamento determinístico de perguntas livres no Copiloto."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

import agents.copilot.integration_cli as cli
from agents.copilot.contracts import DiaryRecord, Query, ThemePrediction
from agents.copilot.integration import IntegratedStore


def _no_router(**_kwargs):
    raise httpx.ConnectError("roteador indisponível")


@pytest.mark.parametrize(("text", "expected"), [
    ("Quando Ana falou sobre trabalho?", "diarios"),
    ("Quando [PESSOA] falou sobre trabalho?", "diarios"),
    ("O que Ana contou sobre os avós?", "diarios"),
    ("O que [PESSOA] contou sobre os avos?", "diarios"),
    ("Quais temas aparecem nos diários?", "temas"),
    ("Quais temas aparecem nos diarios?", "temas"),
    ("Faça um resumo dos relatos", "resumo"),
    ("Faca um resumo dos relatos", "resumo"),
    ("Mostre evidências relacionadas a trabalho", "diarios"),
    ("Em quais datas Ana mencionou os avós?", "diarios"),
    ("Há relatos sobre insônia?", "diarios"),
    ("/diarios trabalho", "diarios"),
    ("/temas", "temas"),
    ("/resumo", "resumo"),
    ("/ajuda", "ajuda"),
    ("Qual é a diferença entre avaliação e testagem psicológica?", "esclarecer"),
    ("O que é transferência na psicologia?", "esclarecer"),
    ("oi", "esclarecer"),
    ("e agora?", "esclarecer"),
    ("Limpe a conversa e abra o histórico.", "esclarecer"),
])
def test_natural_questions_route_without_qwen_router(text, expected, monkeypatch):
    monkeypatch.setattr(cli, "Client", _no_router)
    assert cli._route(text) == expected


def _seed_protected_store(tmp_path, monkeypatch):
    ana_id = str(uuid4())
    bruno_id = str(uuid4())
    store = IntegratedStore(tmp_path / "analytics.sqlite3")
    now = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    store.save(DiaryRecord(
        patient_id=ana_id,
        record_id="ana_work",
        recorded_at=now,
        treated_text="Conversei no trabalho sobre metas da semana.",
        representation_id="rep-ana-1",
        detector_version="test",
        schema_version="2.0.0",
        classification=ThemePrediction(status="ok", primary_theme="desempenho", candidate_score=0.8),
    ))
    store.save(DiaryRecord(
        patient_id=ana_id,
        record_id="ana_grandparents",
        recorded_at=datetime(2026, 10, 20, 12, 0, tzinfo=UTC),
        treated_text="Ajudei meus avós com as compras de domingo.",
        representation_id="rep-ana-2",
        detector_version="test",
        schema_version="2.0.0",
        classification=ThemePrediction(status="ok", primary_theme="vinculos", candidate_score=0.75),
    ))
    store.save(DiaryRecord(
        patient_id=bruno_id,
        record_id="bruno_secret",
        recorded_at=now,
        treated_text="Relato exclusivo do Bruno sobre viagem de trabalho.",
        representation_id="rep-bruno-1",
        detector_version="test",
        schema_version="2.0.0",
        classification=ThemePrediction(status="ok", primary_theme="desempenho", candidate_score=0.9),
    ))

    mapping = {"patient_ana": ana_id, "patient_bruno": bruno_id}
    monkeypatch.setattr(cli, "map_patient", lambda alias, _dir: mapping[alias])
    monkeypatch.setattr(cli, "PrivacyClient", lambda *_: object())
    monkeypatch.setattr(cli, "Client", _no_router)

    def fake_protect_query(query: Query, _client, _directory):
        # Simula a pseudonimização real de nomes próprios na pergunta.
        treated_q = (
            query.question
            .replace("Ana", "[PESSOA]")
            .replace("Bruno", "[PESSOA]")
        )
        return query.model_copy(update={"question": treated_q})

    monkeypatch.setattr(cli, "protect_query", fake_protect_query)
    return ana_id, bruno_id


def test_chat_handles_natural_diary_theme_summary_and_technical_questions(tmp_path, monkeypatch):
    _seed_protected_store(tmp_path, monkeypatch)

    work = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Quando Ana falou sobre trabalho?",
        "days": "all",
    }, directory=tmp_path)
    assert work["status"] == "ok"
    assert work["evidence"]
    assert all(ev["record_id"] == "ana_work" for ev in work["evidence"])
    assert "trabalho" in work["evidence"][0]["quote"].lower()

    grandparents = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "O que Ana contou sobre os avós?",
        "days": "all",
    }, directory=tmp_path)
    assert grandparents["status"] == "ok"
    assert grandparents["evidence"]
    assert all(ev["record_id"] == "ana_grandparents" for ev in grandparents["evidence"])
    assert "avós" in grandparents["evidence"][0]["quote"].lower()

    themes = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Quais temas aparecem nos diários?",
        "days": "all",
    }, directory=tmp_path)
    assert themes["status"] == "ok"
    assert themes["eligible_records"] == 2
    assert themes["theme_counts"]

    summary = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Faça um resumo dos relatos",
        "days": "all",
    }, directory=tmp_path)
    assert summary["analyzed_records"] == 0
    assert "Cobertura: 0 de 2" in summary["answer"]
    assert summary["status"] == "insufficient_evidence"

    technical = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Qual é a diferença entre avaliação e testagem psicológica?",
        "days": "all",
    }, directory=tmp_path)
    assert technical["status"] == "clarification"
    assert "Apoio técnico com IA" in technical["answer"]
    assert "evidence" not in technical


def test_chat_preserves_patient_isolation_and_insufficient_evidence(tmp_path, monkeypatch):
    _seed_protected_store(tmp_path, monkeypatch)

    other_patient = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Quando Bruno falou sobre trabalho?",
        "days": "all",
    }, directory=tmp_path)
    assert other_patient["status"] == "clarification"
    assert "Selecione esse paciente" in other_patient["answer"]
    assert "bruno_secret" not in str(other_patient)

    missing = cli.dispatch("chat", {
        "patient": "patient_ana",
        "question": "Quando Ana falou sobre natação?",
        "days": "all",
    }, directory=tmp_path)
    assert missing["status"] == "insufficient_evidence"
    assert missing["evidence"] == []
