"""Contrato independente entre classificação temática, armazenamento e recuperação."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import (
    UUID4,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from agents.extractor.contracts import Agent1Output

SCHEMA_VERSION = "1.0.0"
_UUID4_ADAPTER = TypeAdapter(UUID4)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ThemePrediction(Contract):
    status: Literal["ok", "error", "not_requested"]
    primary_theme: str | None = None
    candidate_theme: str | None = None
    candidate_score: float | None = Field(default=None, ge=0, le=1)
    abstention_reason: str | None = None
    error_code: str | None = None
    model_version: str | None = None
    score_semantics: Literal["uncalibrated_softmax", "temperature_scaled_softmax"] = (
        "uncalibrated_softmax"
    )

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "ok" and (not self.primary_theme or self.error_code):
            raise ValueError("Classificação válida exige tema e nenhum erro")
        if self.status == "error" and (not self.error_code or self.primary_theme is not None):
            raise ValueError("Falha exige código de erro e nenhum tema inventado")
        if self.status == "not_requested" and any(
            v is not None
            for v in (
                self.primary_theme,
                self.candidate_theme,
                self.candidate_score,
                self.abstention_reason,
                self.error_code,
                self.model_version,
            )
        ):
            raise ValueError("Classificação não solicitada não contém previsões")
        return self


class DiaryRecord(Contract):
    record_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    source_entry_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    source_version: str | None = Field(default=None, pattern=r"^(w|r[1-9][0-9]*)$")
    patient_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    recorded_at: AwareDatetime
    input_type: Literal["text", "audio"] | None = None
    original_text: str | None = Field(default=None, min_length=1, max_length=20000)
    treated_text: str | None = Field(default=None, min_length=1, max_length=200000)
    representation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")
    detector_version: str | None = Field(default=None, min_length=1, max_length=512)
    agent1_output: Agent1Output | None = None
    source_title: str = Field(default="Diário sintético", min_length=1, max_length=4096)
    classification: ThemePrediction = Field(
        default_factory=lambda: ThemePrediction(status="not_requested")
    )
    synthetic: bool = True
    schema_version: Literal["1.0.0", "2.0.0"] = SCHEMA_VERSION

    @model_validator(mode="after")
    def valid_representation(self):
        if self.schema_version == "2.0.0":
            _UUID4_ADAPTER.validate_python(self.patient_id)
            if self.original_text is not None or not all(
                (self.treated_text, self.representation_id, self.detector_version)
            ):
                raise ValueError("Representação protegida inválida")
            if self.agent1_output is not None and (
                self.agent1_output.source_entry_id != self.source_entry_id
                or (
                    self.source_version is not None
                    and self.agent1_output.source_version != self.source_version
                )
                or self.agent1_output.patient_id != self.patient_id
                or self.agent1_output.representation_id != self.representation_id
            ):
                raise ValueError("Artefato do Agente 1 incompatível com o registro")
            if self.agent1_output is not None and any(
                self.treated_text[e.start_char : e.end_char] != e.quote_text
                for subtopic in self.agent1_output.subtemas
                for e in subtopic.evidencias
            ):
                raise ValueError("Evidência do Agente 1 não corresponde à representação tratada")
        elif (
            self.original_text is None
            or len(self.source_title) > 200
            or any((self.treated_text, self.representation_id, self.detector_version))
            or self.agent1_output is not None
            or self.source_entry_id is not None
            or self.source_version is not None
        ):
            raise ValueError("Representação legada inválida")

        base_text = self.treated_text if self.schema_version == "2.0.0" else self.original_text
        if not base_text or not base_text.strip():
            raise ValueError("Texto não pode ser composto apenas por espaços")
        return self

    @property
    def analysis_text(self) -> str:
        if self.schema_version == "2.0.0":
            if not self.treated_text or not self.treated_text.strip():
                raise ValueError("Texto tratado obrigatório para análise")
            return self.treated_text
        if not self.original_text or not self.original_text.strip():
            raise ValueError("Texto ausente para análise")
        return self.original_text

    @property
    def evidence_key(self) -> str:
        if self.representation_id:
            return f"{self.record_id}:{self.representation_id}"
        return self.record_id


class StoredAnalysis(Contract):
    schema_version: Literal["1.0.0"] = "1.0.0"
    record_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    patient_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    entry_id: UUID4
    source_entry_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    source_version: str | None = Field(default=None, pattern=r"^(w|r[1-9][0-9]*)$")
    representation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    detector_version: str = Field(min_length=1, max_length=512)
    created_at: AwareDatetime
    origin: Literal["agent1"] = "agent1"
    agent1_output: Agent1Output
    synthetic: bool = True

    @model_validator(mode="after")
    def consistent(self):
        _UUID4_ADAPTER.validate_python(self.patient_id)
        output = self.agent1_output
        if (
            output.entry_id != self.entry_id
            or output.source_entry_id != self.source_entry_id
            or output.source_version != self.source_version
            or output.patient_id != self.patient_id
            or output.created_at != self.created_at
            or output.representation_id != self.representation_id
        ):
            raise ValueError("StoredAnalysis incompatível com o artefato do Agente 1")
        return self


class Query(Contract):
    patient_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    question: str = Field(min_length=1, max_length=20000)
    treated: bool = False
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def valid_window(self):
        if not self.question.strip() or (not self.treated and len(self.question) > 2000):
            raise ValueError("Pergunta vazia")
        if self.start_at and self.end_at and self.start_at > self.end_at:
            raise ValueError("Início do período posterior ao fim")
        return self


class Evidence(Contract):
    entry_id: UUID4 | None = None
    chunk_id: str
    record_id: str
    entry_id: UUID4 | None = None
    patient_id: str
    recorded_at: AwareDatetime
    source_title: str
    quote: str = Field(min_length=1)
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=1)
    score: float = Field(ge=0)
    representation_id: str | None = None

    @model_validator(mode="after")
    def valid_span(self):
        if self.end_char <= self.start_char or len(self.quote) != self.end_char - self.start_char:
            raise ValueError("Intervalo da evidência inválido")
        return self


class Statement(Contract):
    text: str = Field(min_length=1, max_length=1200)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)


class DraftAnswer(Contract):
    # Empty is a valid model-level abstention; service must not label it a response.
    statements: list[Statement] = Field(max_length=5)


class CopilotAnswer(Contract):
    status: Literal["ok", "insufficient_evidence", "error"]
    patient_id: str
    question: str
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    answer: str
    evidence: list[Evidence] = Field(default_factory=list)
    eligible_records: int = Field(default=0, ge=0)
    theme_counts: dict[str, int] = Field(default_factory=dict)
    generation_mode: Literal["extractive", "ollama"]
    retriever: Literal["bm25", "e5"]
    model: str | None = None
    error_code: str | None = None
    created_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    synthetic: bool = True
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "ok" and (not self.evidence or self.error_code):
            raise ValueError("Resposta exige evidências e nenhum erro")
        if self.status == "error" and not self.error_code:
            raise ValueError("Erro exige código operacional")
        if self.status != "error" and self.error_code:
            raise ValueError("Código operacional reservado a falhas")
        if self.status == "insufficient_evidence" and self.evidence:
            raise ValueError("Insuficiência não deve apresentar evidência como resposta")
        return self
