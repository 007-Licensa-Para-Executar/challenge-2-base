"""Contratos Pydantic do Agente 2 (Orquestrador de Diários via Agente 1 + RAG TCC)."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field

from agents.copilot.contracts import Contract, Evidence
from agents.copilot.tcc_rag import TCCEvidence
from agents.extractor.tools import MentionCountResult, PeriodSummaryResult

Agent2Route = Literal["diary_count", "diary_qa", "tcc_guidance", "hybrid"]


class QueryPlan(Contract):
    """Plano de roteamento e parâmetros extraídos para execução determinística."""

    route: Agent2Route
    target_term: str | None = None
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    clinical_topic: str | None = None
    diary_question: str | None = None


class Agent2Request(Contract):
    """Solicitação do psicólogo ao Agente 2."""

    patient_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    question: str = Field(min_length=1, max_length=4000)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    reference_time: AwareDatetime | None = None
    generation_mode: Literal["extractive", "ollama"] = "extractive"
    top_k: int = Field(default=4, ge=1, le=5)


class GroundedStatement(Contract):
    """Afirmação ou sugestão clínica ancorada explicitamente em IDs recuperados."""

    text: str = Field(min_length=1, max_length=1600)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)


class Agent2Draft(Contract):
    """Resposta estruturada emitida pelo LLM e validada contra o contexto recuperado."""

    statements: list[GroundedStatement] = Field(max_length=8)


class Agent2Response(Contract):
    """Resposta final do Agente 2 com rastreabilidade separada (Agente 1 vs TCC)."""

    status: Literal["ok", "insufficient_evidence", "error"]
    route: Agent2Route
    patient_id: str | None = None
    question: str
    answer: str
    tool_calls: tuple[str, ...] = ()
    mention_count: MentionCountResult | None = None
    period_summary: PeriodSummaryResult | None = None
    diary_evidence: tuple[Evidence, ...] = ()
    tcc_sources: tuple[TCCEvidence, ...] = ()
    error_code: str | None = None
