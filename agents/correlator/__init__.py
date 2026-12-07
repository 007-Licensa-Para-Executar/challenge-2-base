"""Agente 2: Copiloto clínico integrando tools do Agente 1 e RAG híbrido de TCC."""

from .contracts import Agent2Draft, Agent2Request, Agent2Response, Agent2Route, QueryPlan
from .service import Agent2Orchestrator, OllamaAgent2LLM

__all__ = [
    "Agent2Draft",
    "Agent2Orchestrator",
    "Agent2Request",
    "Agent2Response",
    "Agent2Route",
    "OllamaAgent2LLM",
    "QueryPlan",
]
