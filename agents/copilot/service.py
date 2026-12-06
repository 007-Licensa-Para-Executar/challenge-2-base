"""Consultar registros com contexto verificado e fontes materializadas pelo código."""

import logging
import sqlite3
from collections import Counter
from collections.abc import Callable
from typing import Literal

from agents.telemetry import timed

from .contracts import CopilotAnswer, DiaryRecord, Evidence, Query
from .guardrails import contains_forbidden_clinical_claim

_LOGGER = logging.getLogger(__name__)


class CopilotService:
    def __init__(self, store, retriever, generator=None):
        self.store = store
        self.retriever = retriever
        self.generator = generator

    @staticmethod
    def _record_created_at(record):
        created_at = getattr(record, "created_at", None)
        return created_at if created_at is not None else record.recorded_at

    def answer(
        self,
        query: Query,
        generation_mode: Literal["ollama", "extractive"] = "ollama",
        top_k: int = 3,
        *,
        select_evidence: Callable[[list[DiaryRecord], int], list[Evidence]] | None = None,
    ) -> CopilotAnswer:
        if generation_mode not in ("ollama", "extractive") or not 1 <= top_k <= 5:
            raise ValueError("Modo ou quantidade de trechos inválidos")
        backend = self.retriever.backend
        model = getattr(self.generator, "model", None) if generation_mode == "ollama" else None
        common = {
            "patient_id": query.patient_id,
            "question": query.question,
            "start_at": query.start_at,
            "end_at": query.end_at,
            "generation_mode": generation_mode,
            "retriever": backend,
            "model": model,
        }

        def failure(code):
            return CopilotAnswer(
                status="error",
                answer="Falha operacional; nenhuma síntese foi gerada.",
                error_code=code,
                **common,
            )

        try:
            records = self.store.list_records(query)
        except (OSError, sqlite3.Error, ValueError):
            return failure("storage_error")
        for record in records:
            record_ts = self._record_created_at(record)
            if (
                record.patient_id != query.patient_id
                or (query.start_at and record_ts < query.start_at)
                or (query.end_at and record_ts > query.end_at)
            ):
                return failure("context_mismatch")
        counts = dict(
            Counter(
                r.classification.primary_theme for r in records if r.classification.status == "ok"
            )
        )
        common.update(eligible_records=len(records), theme_counts=counts)
        if not records:
            return CopilotAnswer(
                status="insufficient_evidence",
                answer="Nenhum registro desta pessoa no período solicitado.",
                **common,
            )
        from .retriever import RetrievalError

        finish = timed("retrieval")
        try:
            evidence = (
                select_evidence(records, top_k) if select_evidence
                else self.retriever.search(records, query.question, top_k=top_k)
            )
        except RetrievalError as error:
            finish("error")
            return failure(error.code)
        finish("ok" if evidence else "empty")
        if not evidence:
            return CopilotAnswer(
                status="insufficient_evidence",
                answer="Não foram encontrados trechos suficientes para responder.",
                **common,
            )
        originals = {r.record_id: r for r in records}
        if not all(
            self._valid_evidence(
                ev,
                originals,
                query,
                allow_separate_analysis=select_evidence is not None,
            )
            for ev in evidence
        ):
            return failure("invalid_evidence")
        if generation_mode == "extractive":
            answer = "Trechos recuperados (sem síntese por LLM):\n" + "\n".join(
                f"[{ev.chunk_id}] {ev.quote}" for ev in evidence
            )
            if contains_forbidden_clinical_claim(answer):
                _LOGGER.warning(
                    "Resposta bloqueada por guardrail",
                    extra={
                        "guardrail": "forbidden_clinical_claim",
                        "generation_mode": generation_mode,
                    },
                )
                return CopilotAnswer(
                    status="insufficient_evidence",
                    answer="Os trechos encontrados não podem ser sintetizados sem afirmação clínica.",
                    **common,
                )
            return CopilotAnswer(status="ok", answer=answer, evidence=evidence, **common)
        if self.generator is None:
            return failure("generator_unavailable")
        from .model import GenerationError, OllamaGenerator

        finish_generation = timed("generation")
        try:
            if select_evidence and isinstance(self.generator, OllamaGenerator):
                draft = self.generator.generate(query, evidence, compact_references=True)
            else:
                draft = self.generator.generate(query, evidence)
        except GenerationError as error:
            finish_generation("timeout" if error.code == "generation_timeout" else "error")
            if error.code == "insufficient_evidence":
                return CopilotAnswer(
                    status="insufficient_evidence",
                    answer="A síntese não foi gerada; os trechos encontrados estão disponíveis abaixo.",
                    evidence=evidence,
                    **common,
                )
            return failure(error.code)
        finish_generation("ok")
        allowed = {ev.chunk_id: ev for ev in evidence}
        if not draft.statements:
            return CopilotAnswer(
                status="insufficient_evidence",
                answer="A síntese não foi gerada; os trechos encontrados estão disponíveis abaixo.",
                evidence=evidence,
                **common,
            )
        if any(
            ref not in allowed for statement in draft.statements for ref in statement.evidence_ids
        ):
            return failure("invalid_citation")
        used = {ref for statement in draft.statements for ref in statement.evidence_ids}
        answer = "\n".join(
            statement.text + " " + " ".join(f"[{ref}]" for ref in statement.evidence_ids)
            for statement in draft.statements
        )
        if contains_forbidden_clinical_claim(answer):
            _LOGGER.warning(
                "Resposta bloqueada por guardrail",
                extra={
                    "guardrail": "forbidden_clinical_claim",
                    "generation_mode": generation_mode,
                },
            )
            return CopilotAnswer(
                status="insufficient_evidence",
                answer="Os trechos encontrados não sustentaram uma resposta sem afirmação clínica.",
                **common,
            )
        return CopilotAnswer(
            status="ok",
            answer=answer,
            evidence=[ev for ev in evidence if ev.chunk_id in used],
            **common,
        )

    @staticmethod
    def _valid_evidence(
        ev: Evidence,
        records,
        query: Query,
        *,
        allow_separate_analysis: bool = False,
    ) -> bool:
        record = records.get(ev.record_id)
        return bool(
            record is not None
            and ev.patient_id == query.patient_id
            and (
                ev.entry_id
                == (record.agent1_output.entry_id if record.agent1_output is not None else None)
                or (
                    allow_separate_analysis
                    and record.agent1_output is None
                    and ev.entry_id is not None
                )
            )
            and ev.recorded_at == record.recorded_at
            and ev.source_title == record.source_title
            and ev.representation_id == record.representation_id
            and ev.end_char <= len(record.analysis_text)
            and ev.quote == record.analysis_text[ev.start_char : ev.end_char]
            and ev.chunk_id == f"{record.evidence_key}:{ev.start_char}:{ev.end_char}"
        )
