"""Orquestrador do Agente 2: comunica com tools do Agente 1 e consulta a base TCC."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Protocol

import httpx
import ollama
from pydantic import ValidationError

from agents.copilot.contracts import Evidence
from agents.copilot.tcc_rag import TCCEvidence, TCCRetriever
from agents.extractor.tools import Agent1Toolbox, MentionCountResult, PeriodSummaryResult
from agents.shared.llm_config import DEFAULT_LOCALHOST_OLLAMA_HOST
from agents.shared.ollama_client import build_ollama_client

from .contracts import Agent2Draft, Agent2Request, Agent2Response, Agent2Route, QueryPlan
from .prompt import AGENT2_SYSTEM_PROMPT, build_agent2_user_prompt

_TEMPORAL_TRAILING_RE = re.compile(
    r"\s+(?:na|no|nos|nas|em|durante|faz|ha)\s+"
    r"(?:semana\s+passada|ultima\s+semana|ultimo\s+mes|mes\s+passado|"
    r"ultim[oa]s?\s+\d+\s+(?:dias?|semanas?|meses)|ontem|hoje)\s*$",
    re.IGNORECASE,
)
_COUNT_PATTERNS = (
    re.compile(
        r"quantas?\s+vezes\b.*?\b(?:citou|mencionou|falou(?:\s+(?:de|da|do|sobre))?|"
        r"escreveu(?:\s+sobre)?|apareceu)\s+(.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"quantos?\s+relatos\b.*?\b(?:sobre|citam|mencionam|trazem)\s+(.+)",
        re.IGNORECASE,
    ),
    re.compile(r"(?:frequencia|ocorrencias)\s+(?:de|da|do)\s+(.+)", re.IGNORECASE),
)
_TCC_CUES = (
    "tcc",
    "cognitivo",
    "comportamental",
    "como abordar",
    "como posso abordar",
    "como conduzir",
    "conduzir esse paciente",
    "conduzir o paciente",
    "dificuldade com",
    "estrategia",
    "intervencao",
    "tecnica",
    "manejo",
    "protocolo",
    "ativacao comportamental",
    "rpd",
)


class Agent2LLM(Protocol):
    """Interface mínima de geração estruturada para facilitar testes e troca de provedor."""

    def generate(self, system_prompt: str, user_prompt: str) -> Agent2Draft: ...


class OllamaAgent2LLM:
    """Adaptador local do Ollama com saída estruturada validada por Agent2Draft."""

    def __init__(
        self,
        model: str = "qwen3:4b",
        host: str = DEFAULT_LOCALHOST_OLLAMA_HOST,
        timeout: float = 90.0,
    ) -> None:
        self.model = model
        self.client = build_ollama_client(
            host=host, timeout=timeout, client_cls=ollama.Client
        )

    def generate(self, system_prompt: str, user_prompt: str) -> Agent2Draft:
        try:
            response = self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                format=Agent2Draft.model_json_schema(),
                options={"temperature": 0, "num_ctx": 4096, "num_predict": 768},
                think=False,
                stream=False,
            )
        except httpx.TimeoutException as exc:
            raise RuntimeError("generation_timeout") from exc
        except (httpx.ConnectError, ConnectionError, OSError) as exc:
            raise RuntimeError("service_unavailable") from exc
        except (ollama.ResponseError, httpx.HTTPError) as exc:
            raise RuntimeError("generation_service_error") from exc

        content = response.get("message", {}).get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("invalid_response")
        try:
            return Agent2Draft.model_validate(json.loads(content))
        except (ValueError, ValidationError) as exc:
            raise RuntimeError("invalid_response") from exc


def _fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )


def _clean_term(raw: str) -> str:
    trimmed = raw.strip(" ?!.,;:\"'“”")
    # Remove cauda temporal sem alterar o termo original fora da cauda.
    folded_tail = _TEMPORAL_TRAILING_RE.search(_fold(trimmed))
    if folded_tail:
        trimmed = trimmed[: folded_tail.start()].strip(" ?!.,;:\"'“”")
    for prefix in ("sobre ", "o ", "a ", "os ", "as ", "um ", "uma "):
        if _fold(trimmed).startswith(prefix):
            trimmed = trimmed[len(prefix) :].strip()
            break
    return trimmed


def _resolve_window(request: Agent2Request) -> tuple[datetime | None, datetime | None]:
    if request.start_at is not None or request.end_at is not None:
        return request.start_at, request.end_at
    ref = request.reference_time or datetime.now(UTC)
    folded = _fold(request.question)
    if match := re.search(r"(?:faz|ha|ultim[oa]s?)\s+(\d+)\s+semanas?", folded):
        days = int(match.group(1)) * 7
        return ref - timedelta(days=days), ref
    if match := re.search(r"ultim[oa]s?\s+(\d+)\s+dias?", folded):
        days = int(match.group(1))
        return ref - timedelta(days=days), ref
    if "semana passada" in folded or "ultima semana" in folded:
        return ref - timedelta(days=7), ref
    if "ultimo mes" in folded or "mes passado" in folded:
        return ref - timedelta(days=30), ref
    return None, None


class Agent2Orchestrator:
    """Agente 2: orquestra queries ao Agente 1 e recuperação híbrida na base TCC."""

    def __init__(
        self,
        agent1_tools: Agent1Toolbox,
        tcc_retriever: TCCRetriever | None = None,
        llm: Agent2LLM | None = None,
    ) -> None:
        self.agent1 = agent1_tools
        self.tcc = tcc_retriever
        self.llm = llm

    def plan_query(self, request: Agent2Request) -> QueryPlan:
        """Determina a rota (contagem, diário, TCC ou híbrido), termo e janela temporal."""
        start_at, end_at = _resolve_window(request)
        folded = _fold(request.question)

        for pattern in _COUNT_PATTERNS:
            match = pattern.search(request.question)
            if match:
                term = _clean_term(match.group(1))
                if term:
                    return QueryPlan(
                        route="diary_count",
                        target_term=term,
                        start_at=start_at,
                        end_at=end_at,
                        diary_question=request.question,
                    )

        wants_tcc = any(cue in folded for cue in _TCC_CUES)
        if wants_tcc:
            has_patient_scope = bool(request.patient_id)
            route: Agent2Route = "hybrid" if has_patient_scope else "tcc_guidance"
            return QueryPlan(
                route=route,
                start_at=start_at,
                end_at=end_at,
                clinical_topic=request.question,
                diary_question=request.question if has_patient_scope else None,
            )

        return QueryPlan(
            route="diary_qa",
            start_at=start_at,
            end_at=end_at,
            diary_question=request.question,
        )

    def answer(self, request: Agent2Request) -> Agent2Response:
        """Executa o fluxo do Agente 2 combinando tools do Agente 1 e RAG TCC."""
        plan = self.plan_query(request)
        tool_calls: list[str] = []
        mention_count: MentionCountResult | None = None
        period_summary: PeriodSummaryResult | None = None
        diary_evidence: list[Evidence] = []
        tcc_sources: list[TCCEvidence] = []

        if plan.route == "diary_count":
            if not request.patient_id:
                return Agent2Response(
                    status="insufficient_evidence",
                    route=plan.route,
                    question=request.question,
                    answer="Informe patient_id para consultar contagens nos diários.",
                )
            term = plan.target_term or request.question
            tool_calls.append(f"agent1.count_mentions(term={term!r})")
            mention_count = self.agent1.count_mentions(
                request.patient_id,
                term,
                start_at=plan.start_at,
                end_at=plan.end_at,
            )
            tool_calls.append("agent1.aggregate_period")
            period_summary = self.agent1.aggregate_period(
                request.patient_id,
                start_at=plan.start_at,
                end_at=plan.end_at,
            )
            if mention_count.total_records_in_period == 0:
                return Agent2Response(
                    status="insufficient_evidence",
                    route=plan.route,
                    patient_id=request.patient_id,
                    question=request.question,
                    answer="Nenhum registro encontrado para este paciente no período solicitado.",
                    tool_calls=tuple(tool_calls),
                    mention_count=mention_count,
                    period_summary=period_summary,
                )
            answer_text = self._format_count_answer(mention_count)
            return Agent2Response(
                status="ok",
                route=plan.route,
                patient_id=request.patient_id,
                question=request.question,
                answer=answer_text,
                tool_calls=tuple(tool_calls),
                mention_count=mention_count,
                period_summary=period_summary,
            )

        if plan.route in {"diary_qa", "hybrid"} and request.patient_id:
            tool_calls.append("agent1.aggregate_period")
            period_summary = self.agent1.aggregate_period(
                request.patient_id,
                start_at=plan.start_at,
                end_at=plan.end_at,
            )
            tool_calls.append("agent1.search_diary_rag")
            diary_evidence = self.agent1.search_diary_rag(
                request.patient_id,
                plan.diary_question or request.question,
                start_at=plan.start_at,
                end_at=plan.end_at,
                top_k=request.top_k,
            )

        effective_route = plan.route
        if plan.route == "hybrid" and (period_summary is None or period_summary.total_records == 0):
            # Se o paciente não tem registros na janela, segue com orientação TCC explicitando a ausência.
            effective_route = "tcc_guidance"

        if plan.route in {"tcc_guidance", "hybrid"}:
            if self.tcc is None:
                return Agent2Response(
                    status="error",
                    route=effective_route,
                    patient_id=request.patient_id,
                    question=request.question,
                    answer="Base de conhecimento TCC não configurada.",
                    tool_calls=tuple(tool_calls),
                    error_code="tcc_base_unavailable",
                )
            tcc_query = self._build_tcc_query(request.question, period_summary)
            tool_calls.append("tcc_rag.search")
            tcc_sources = self.tcc.search(tcc_query, top_k=request.top_k)

        if effective_route == "diary_qa" and not diary_evidence:
            return Agent2Response(
                status="insufficient_evidence",
                route=effective_route,
                patient_id=request.patient_id,
                question=request.question,
                answer="Não foram encontrados trechos suficientes nos diários do paciente para responder.",
                tool_calls=tuple(tool_calls),
                period_summary=period_summary,
            )

        if effective_route in {"tcc_guidance", "hybrid"} and not tcc_sources and not diary_evidence:
            return Agent2Response(
                status="insufficient_evidence",
                route=effective_route,
                patient_id=request.patient_id,
                question=request.question,
                answer="Não foram encontrados trechos na base de TCC nem nos diários para fundamentar a orientação.",
                tool_calls=tuple(tool_calls),
                period_summary=period_summary,
            )

        if request.generation_mode == "ollama":
            return self._generate_with_llm(
                request=request,
                route=effective_route,
                tool_calls=tuple(tool_calls),
                mention_count=mention_count,
                period_summary=period_summary,
                diary_evidence=diary_evidence,
                tcc_sources=tcc_sources,
            )

        answer_text = self._format_extractive_answer(
            route=effective_route,
            period_summary=period_summary,
            diary_evidence=diary_evidence,
            tcc_sources=tcc_sources,
        )
        return Agent2Response(
            status="ok",
            route=effective_route,
            patient_id=request.patient_id,
            question=request.question,
            answer=answer_text,
            tool_calls=tuple(tool_calls),
            mention_count=mention_count,
            period_summary=period_summary,
            diary_evidence=tuple(diary_evidence),
            tcc_sources=tuple(tcc_sources),
        )

    @staticmethod
    def _build_tcc_query(question: str, summary: PeriodSummaryResult | None) -> str:
        if summary is None or summary.total_records == 0:
            return question
        hints = [
            *summary.theme_counts.keys(),
            *[s.nome for s in summary.top_subtemas[:3]],
            *summary.sentiment_counts.keys(),
        ]
        extra = " ".join(dict.fromkeys(h for h in hints if h))
        return f"{question} {extra}".strip()

    @staticmethod
    def _format_count_answer(count: MentionCountResult) -> str:
        header = (
            f"Consulta determinística no Agente 1 ({count.total_records_in_period} registro(s) no período): "
            f"o termo '{count.term}' foi citado {count.total_mentions} vez(es) "
            f"em {count.records_with_mention} registro(s)."
        )
        if not count.evidences:
            return header
        lines = [header, "Trechos encontrados:"]
        for ev in count.evidences[:5]:
            lines.append(
                f"- [{ev.record_id} | {ev.recorded_at.date().isoformat()} | {ev.macro_tema}] {ev.quote}"
            )
        return "\n".join(lines)

    @staticmethod
    def _format_extractive_answer(
        *,
        route: Agent2Route,
        period_summary: PeriodSummaryResult | None,
        diary_evidence: list[Evidence],
        tcc_sources: list[TCCEvidence],
    ) -> str:
        sections: list[str] = []
        if period_summary is not None and period_summary.total_records > 0:
            top_subs = ", ".join(
                f"{s.nome} ({s.ocorrencias}x)" for s in period_summary.top_subtemas[:4]
            )
            sections.append(
                f"Panorama do Agente 1 ({period_summary.total_records} relato(s), "
                f"polaridade média {period_summary.avg_polarity}): "
                f"temas={period_summary.theme_counts}"
                + (f"; subtemas={top_subs}" if top_subs else "")
            )
        if diary_evidence:
            diary_lines = [
                f"- [{ev.chunk_id}] ({ev.recorded_at.date().isoformat()}) {ev.quote}"
                for ev in diary_evidence
            ]
            sections.append("Evidências dos diários (Agente 1):\n" + "\n".join(diary_lines))
        if tcc_sources:
            tcc_lines = [
                f"- [{src.chunk_id}] {src.title} — {src.section}: {src.quote}"
                for src in tcc_sources
            ]
            sections.append(
                "Referências recuperadas na base TCC (apoio clínico ao psicólogo):\n"
                + "\n".join(tcc_lines)
            )
        if route == "tcc_guidance" and period_summary is not None and period_summary.total_records == 0:
            sections.insert(0, "Observação: nenhum relato deste paciente foi encontrado no período; orientação baseada na base TCC.")
        return "\n\n".join(sections)

    def _generate_with_llm(
        self,
        *,
        request: Agent2Request,
        route: Agent2Route,
        tool_calls: tuple[str, ...],
        mention_count: MentionCountResult | None,
        period_summary: PeriodSummaryResult | None,
        diary_evidence: list[Evidence],
        tcc_sources: list[TCCEvidence],
    ) -> Agent2Response:
        if self.llm is None:
            return Agent2Response(
                status="error",
                route=route,
                patient_id=request.patient_id,
                question=request.question,
                answer="Gerador LLM não configurado.",
                tool_calls=tool_calls,
                error_code="generator_unavailable",
            )
        user_prompt = build_agent2_user_prompt(
            question=request.question,
            route=route,
            mention_count=mention_count.model_dump(mode="json") if mention_count else None,
            period_summary=period_summary.model_dump(mode="json") if period_summary else None,
            diary_evidence=[ev.model_dump(mode="json") for ev in diary_evidence],
            tcc_sources=[src.model_dump(mode="json") for src in tcc_sources],
        )
        try:
            draft = self.llm.generate(AGENT2_SYSTEM_PROMPT, user_prompt)
        except RuntimeError as exc:
            return Agent2Response(
                status="error",
                route=route,
                patient_id=request.patient_id,
                question=request.question,
                answer="Falha operacional ao gerar síntese pelo Agente 2.",
                tool_calls=tool_calls,
                error_code=str(exc),
            )
        if not draft.statements:
            return Agent2Response(
                status="insufficient_evidence",
                route=route,
                patient_id=request.patient_id,
                question=request.question,
                answer="As evidências recuperadas não sustentaram uma resposta.",
                tool_calls=tool_calls,
                mention_count=mention_count,
                period_summary=period_summary,
            )
        allowed_ids = {ev.chunk_id for ev in diary_evidence} | {src.chunk_id for src in tcc_sources}
        cited = {ref for st in draft.statements for ref in st.evidence_ids}
        if not cited.issubset(allowed_ids):
            return Agent2Response(
                status="error",
                route=route,
                patient_id=request.patient_id,
                question=request.question,
                answer="Síntese rejeitada por conter citação fora das fontes recuperadas.",
                tool_calls=tool_calls,
                error_code="invalid_citation",
            )
        answer_lines = [
            st.text + " " + " ".join(f"[{ref}]" for ref in st.evidence_ids)
            for st in draft.statements
        ]
        return Agent2Response(
            status="ok",
            route=route,
            patient_id=request.patient_id,
            question=request.question,
            answer="\n".join(answer_lines),
            tool_calls=tool_calls,
            mention_count=mention_count,
            period_summary=period_summary,
            diary_evidence=tuple(ev for ev in diary_evidence if ev.chunk_id in cited),
            tcc_sources=tuple(src for src in tcc_sources if src.chunk_id in cited),
        )
