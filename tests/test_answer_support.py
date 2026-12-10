"""Testes da avaliação de sustentação da geração separada da recuperação."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from agents.copilot.contracts import (
    CopilotAnswer,
    DiaryRecord,
    DraftAnswer,
    Evidence,
    Query,
    Statement,
)
from agents.copilot.model import GenerationError
from agents.copilot.retriever import Retriever, chunk_record
from evaluation.answer_support import evaluate_answer_support
from evaluation.patient_rag import DEMO_ROOT, evaluate_patient_rag, load_jsonl


def _demo_records() -> list[DiaryRecord]:
    return [DiaryRecord.model_validate(r) for r in load_jsonl(DEMO_ROOT / "diaries.jsonl")]


def _evidence_for(records: list[DiaryRecord], record_id: str) -> list[Evidence]:
    record = next(r for r in records if r.record_id == record_id)
    return chunk_record(record, 600)


def test_separates_retrieval_false_positive_from_generation_abstention():
    records = _demo_records()
    questions = [
        q
        for q in load_jsonl(DEMO_ROOT / "questions.jsonl")
        if q["query_id"] in {"test_01", "test_05", "test_06"}
    ]
    retriever = Retriever("bm25")
    retrieval_report = evaluate_patient_rag(records, questions, retriever)

    # Na recuperação, test_05 ("cartão bancário") recupera bruno_10 ("cartão-postal"),
    # então a abstenção apenas da busca é 1/2 (0.50).
    assert retrieval_report["correct_abstention_rate"] == 0.5

    retrieved_by_query: dict[str, list[Evidence]] = {}
    for detail in retrieval_report["details"]:
        qid = detail["query_id"]
        chunks: list[Evidence] = []
        for rec_id in detail["retrieved_record_ids"]:
            chunks.extend(_evidence_for(records, rec_id))
        retrieved_by_query[qid] = chunks

    def fake_qwen(query: Query, evidence: list[Evidence]) -> DraftAnswer:
        if not evidence or "cartão bancário" in query.question.casefold():
            raise GenerationError("insufficient_evidence")
        return DraftAnswer(
            statements=[
                Statement(
                    text="Os relatos mencionam organização de consultas e cuidados com os avós.",
                    evidence_ids=[evidence[0].chunk_id],
                )
            ]
        )

    gen_report = evaluate_answer_support(questions, retrieved_by_query, fake_qwen)
    assert gen_report["evaluated"] is True
    assert gen_report["denominators"] == {
        "total_questions": 3,
        "with_source": 1,
        "without_source": 2,
        "answered_ok": 1,
    }
    assert gen_report["metrics"] == {
        "grounded_response_rate": 1.0,
        "without_source_abstention_rate": 1.0,
        "error_rate": 0.0,
    }
    assert gen_report["counts"] == {
        "grounded_ok": 1,
        "ungrounded_ok": 0,
        "abstained_without_source": 2,
        "errors": 0,
    }


def test_flags_ungrounded_answers_and_fabricated_chunk_ids():
    records = _demo_records()
    ev_ana = _evidence_for(records, "ana_01")
    cases = [
        {
            "query_id": "q_grounded",
            "patient_id": "patient_ana",
            "question": "Quais cuidados foram descritos?",
            "expected_record_ids": ["ana_01"],
            "expected_abstention": False,
        },
        {
            "query_id": "q_fabricated_ref",
            "patient_id": "patient_ana",
            "question": "O que foi registrado sobre trabalho?",
            "expected_record_ids": ["ana_02"],
            "expected_abstention": False,
        },
        {
            "query_id": "q_no_evidence_answered",
            "patient_id": "patient_ana",
            "question": "Qual o número do passaporte?",
            "expected_record_ids": [],
            "expected_abstention": True,
        },
    ]
    retrieved = {
        "q_grounded": ev_ana,
        "q_fabricated_ref": ev_ana,
        "q_no_evidence_answered": [],
    }

    def ungrounded_generator(query: Query, evidence: list[Evidence]) -> DraftAnswer:
        if "cuidados" in query.question:
            return DraftAnswer(
                statements=[Statement(text="Cuidados registrados.", evidence_ids=[ev_ana[0].chunk_id])]
            )
        return DraftAnswer(
            statements=[Statement(text="Afirmação sem base.", evidence_ids=["ana_99:0:10"])]
        )

    report = evaluate_answer_support(cases, retrieved, ungrounded_generator)
    assert report["denominators"]["answered_ok"] == 3
    assert report["counts"]["grounded_ok"] == 1
    assert report["counts"]["ungrounded_ok"] == 2
    assert report["counts"]["abstained_without_source"] == 0
    assert report["metrics"]["grounded_response_rate"] == pytest.approx(1 / 3, rel=1e-3)
    assert report["metrics"]["without_source_abstention_rate"] == 0.0


def test_counts_operational_errors_and_leaks_no_content_or_patient_ids():
    records = _demo_records()
    ev_ana = _evidence_for(records, "ana_01")
    cases = [
        {
            "query_id": "q_err",
            "patient_id": "patient_ana",
            "question": "Pergunta sensível sobre a rotina",
            "expected_record_ids": ["ana_01"],
            "expected_abstention": False,
        },
        {
            "query_id": "q_abstain",
            "patient_id": "patient_ana",
            "question": "Pergunta sem fonte no corpus",
            "expected_record_ids": [],
            "expected_abstention": True,
        },
    ]

    def mixed_generator(query: Query, evidence: list[Evidence]) -> CopilotAnswer:
        if not evidence:
            return CopilotAnswer(
                status="insufficient_evidence",
                patient_id=query.patient_id,
                question=query.question,
                answer="Não foram encontrados trechos suficientes.",
                evidence=[],
                generation_mode="ollama",
                retriever="bm25",
                model="qwen3:4b",
                created_at=datetime(2026, 12, 10, tzinfo=UTC),
            )
        raise GenerationError("service_unavailable")

    report = evaluate_answer_support(
        cases,
        {"q_err": ev_ana, "q_abstain": []},
        mixed_generator,
    )
    assert report["counts"]["errors"] == 1
    assert report["counts"]["abstained_without_source"] == 1
    assert report["metrics"]["error_rate"] == 0.5
    assert report["metrics"]["grounded_response_rate"] is None

    serialized = json.dumps(report, ensure_ascii=False)
    assert "patient_ana" not in serialized
    assert "Pergunta sensível" not in serialized
    assert "Levei meus avós" not in serialized


def test_unconfigured_generator_returns_explicit_null_metrics():
    cases = load_jsonl(DEMO_ROOT / "questions.jsonl")[:2]
    report = evaluate_answer_support(cases, {}, generator=None)
    assert report["evaluated"] is False
    assert report["denominators"]["total_questions"] == 2
    assert report["metrics"] == {
        "grounded_response_rate": None,
        "without_source_abstention_rate": None,
        "error_rate": None,
    }


def test_rejects_empty_cases():
    with pytest.raises(ValueError, match="ao menos um caso"):
        evaluate_answer_support([], {}, generator=None)