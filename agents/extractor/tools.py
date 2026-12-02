"""Persistência estruturada e tools de consulta do Agente 1 (para uso pelo Agente 2)."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from agents.copilot.contracts import DiaryRecord, Evidence, ThemePrediction
from agents.copilot.retriever import Retriever

from .contracts import Agent1Output

_LINKED_TOKEN_RE = re.compile(r"\[(?:PERSON|ORG|LOCATION)_[A-Za-z0-9_-]+\]")


def _fold(text: str) -> str:
    """Normaliza caixa e remove diacríticos mantendo índices aproximados para busca."""
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


class Agent1StoredEntry(BaseModel):
    """Registro persistido após processamento pelo Agente 1 e anonimização."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    patient_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    recorded_at: AwareDatetime
    treated_text: str = Field(min_length=1, max_length=200000)
    anonymized: bool = True
    representation_id: str | None = None
    detector_version: str | None = None
    source_title: str = Field(default="Diário (Agente 1)", min_length=1, max_length=4096)
    agent1: Agent1Output

    def to_diary_record(self) -> DiaryRecord:
        """Converte para DiaryRecord compatível com o Retriever compartilhado."""
        return DiaryRecord(
            record_id=self.record_id,
            patient_id=self.patient_id,
            recorded_at=self.recorded_at,
            original_text=self.treated_text[:20000],
            source_title=self.source_title[:200],
            classification=ThemePrediction(
                status="ok",
                primary_theme=self.agent1.macro_tema_validado.value,
                candidate_theme=self.agent1.macro_tema_validado.value,
                candidate_score=self.agent1.confianca_macro_tema,
                model_version="agent1",
            ),
            synthetic=True,
            schema_version="1.0.0",
        )


class MentionEvidence(BaseModel):
    """Ocorrência rastreável de um termo ou subtema em um registro do Agente 1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str
    recorded_at: AwareDatetime
    match_source: Literal["treated_text", "agent1_subtema"]
    quote: str
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)
    macro_tema: str
    subtemas: tuple[str, ...] = ()


class MentionCountResult(BaseModel):
    """Resultado determinístico da contagem de menções no banco do Agente 1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    patient_id: str
    term: str
    treated_term: str | None = None
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    total_records_in_period: int = Field(ge=0)
    records_with_mention: int = Field(ge=0)
    text_mentions: int = Field(ge=0)
    subtema_mentions: int = Field(ge=0)
    total_mentions: int = Field(ge=0)
    evidences: tuple[MentionEvidence, ...] = ()


class SubtemaAggregate(BaseModel):
    """Estatística agregada de um subtema extraído pelo Agente 1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    nome: str
    ocorrencias: int = Field(ge=1)
    polaridade_media: float
    sentimento_predominante: str


class PeriodSummaryResult(BaseModel):
    """Resumo quantitativo determinístico de registros do Agente 1 em um período."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    patient_id: str
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    total_records: int = Field(ge=0)
    theme_counts: dict[str, int] = Field(default_factory=dict)
    sentiment_counts: dict[str, int] = Field(default_factory=dict)
    avg_polarity: float | None = None
    top_subtemas: tuple[SubtemaAggregate, ...] = ()
    risk_record_ids: tuple[str, ...] = ()


class Agent1Store:
    """Persistência SQLite unificada de relatos tratados + saída estruturada do Agente 1."""

    table = "agent1_entries"

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).expanduser()

    def save(self, entry: Agent1StoredEntry) -> str:
        """Salva ou ignora se já existir com mesmo conteúdo; falha se houver conflito."""
        entry = Agent1StoredEntry.model_validate(entry.model_dump())
        if entry.agent1.patient_id != entry.patient_id:
            raise ValueError("patient_id divergente entre registro e saída do Agente 1")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {self.table} ("
                "record_id TEXT PRIMARY KEY, "
                "patient_id TEXT NOT NULL, "
                "recorded_at TEXT NOT NULL, "
                "treated_text TEXT NOT NULL, "
                "anonymized INTEGER NOT NULL, "
                "representation_id TEXT, "
                "detector_version TEXT, "
                "source_title TEXT NOT NULL, "
                "agent1_json TEXT NOT NULL)"
            )
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS {self.table}_patient_time "
                f"ON {self.table}(patient_id, recorded_at, record_id)"
            )
            existing = conn.execute(
                f"SELECT patient_id, treated_text FROM {self.table} WHERE record_id = ?",
                (entry.record_id,),
            ).fetchone()
            if existing is not None:
                if existing[0] == entry.patient_id and existing[1] == entry.treated_text:
                    return "skipped"
                raise ValueError("record_id já existe com outro conteúdo")
            conn.execute(
                f"INSERT INTO {self.table} VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry.record_id,
                    entry.patient_id,
                    _timestamp(entry.recorded_at),
                    entry.treated_text,
                    int(entry.anonymized),
                    entry.representation_id,
                    entry.detector_version,
                    entry.source_title,
                    entry.agent1.model_dump_json(),
                ),
            )
        return "saved"

    def list_entries(
        self,
        patient_id: str,
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
    ) -> list[Agent1StoredEntry]:
        """Lista registros de um único paciente no intervalo inclusivo."""
        if not self.db_path.exists():
            return []
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (self.table,)
            ).fetchone():
                return []
            clauses = ["patient_id = ?"]
            params: list[Any] = [patient_id]
            if start_at is not None:
                clauses.append("recorded_at >= ?")
                params.append(_timestamp(start_at))
            if end_at is not None:
                clauses.append("recorded_at <= ?")
                params.append(_timestamp(end_at))
            rows = conn.execute(
                f"SELECT record_id, patient_id, recorded_at, treated_text, anonymized, "
                f"representation_id, detector_version, source_title, agent1_json "
                f"FROM {self.table} WHERE " + " AND ".join(clauses) + " ORDER BY recorded_at, record_id",
                params,
            ).fetchall()
        result: list[Agent1StoredEntry] = []
        for row in rows:
            agent1 = Agent1Output.model_validate_json(row[8])
            entry = Agent1StoredEntry(
                record_id=row[0],
                patient_id=row[1],
                recorded_at=datetime.fromisoformat(row[2]),
                treated_text=row[3],
                anonymized=bool(row[4]),
                representation_id=row[5],
                detector_version=row[6],
                source_title=row[7],
                agent1=agent1,
            )
            if entry.patient_id != patient_id:
                raise ValueError("Escopo de paciente violado na leitura")
            result.append(entry)
        return result


class Agent1Toolbox:
    """Conjunto de tools determinísticas do Agente 1 consultadas pelo Agente 2."""

    def __init__(
        self,
        store: Agent1Store,
        *,
        query_protect_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        self.store = store
        self.query_protect_fn = query_protect_fn

    def query_records(
        self,
        patient_id: str,
        *,
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
        macro_tema: str | None = None,
        subtema: str | None = None,
        keyword: str | None = None,
        sentiment: str | None = None,
        limit: int = 20,
    ) -> list[Agent1StoredEntry]:
        """Consulta registros do Agente 1 por filtros estruturados e palavra-chave."""
        entries = self.store.list_entries(patient_id, start_at=start_at, end_at=end_at)
        macro_norm = _fold(macro_tema) if macro_tema else None
        subtema_norm = _fold(subtema) if subtema else None
        keyword_norm = _fold(keyword) if keyword else None
        sentiment_norm = _fold(sentiment) if sentiment else None

        matched: list[Agent1StoredEntry] = []
        for entry in entries:
            if macro_norm and _fold(entry.agent1.macro_tema_validado.value) != macro_norm:
                continue
            if sentiment_norm and _fold(entry.agent1.sentimento_predominante.value) != sentiment_norm:
                continue
            if subtema_norm and not any(
                subtema_norm in _fold(sub.nome) or subtema_norm in _fold(sub.descricao)
                for sub in entry.agent1.subtemas
            ):
                continue
            if keyword_norm:
                in_text = keyword_norm in _fold(entry.treated_text)
                in_subs = any(
                    keyword_norm in _fold(sub.nome)
                    or keyword_norm in _fold(sub.descricao)
                    or any(keyword_norm in _fold(ev.quote_text) for ev in sub.evidencias)
                    for sub in entry.agent1.subtemas
                )
                if not (in_text or in_subs):
                    continue
            matched.append(entry)
        return matched[:limit]

    def count_mentions(
        self,
        patient_id: str,
        term: str,
        *,
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
    ) -> MentionCountResult:
        """Conta menções exatas no texto tratado e nos subtemas do Agente 1."""
        clean_term = term.strip()
        if not clean_term:
            raise ValueError("Termo de contagem não pode ser vazio")

        entries = self.store.list_entries(patient_id, start_at=start_at, end_at=end_at)
        treated_term: str | None = None
        if self.query_protect_fn is not None:
            candidate = self.query_protect_fn(patient_id, clean_term)
            if candidate and candidate != clean_term and _LINKED_TOKEN_RE.search(candidate):
                treated_term = candidate

        patterns = [_word_pattern(_fold(clean_term))]
        if treated_term:
            for token in _LINKED_TOKEN_RE.findall(treated_term):
                patterns.append(re.compile(re.escape(_fold(token))))

        evidences: list[MentionEvidence] = []
        records_with_mention: set[str] = set()
        text_mentions = 0
        subtema_mentions = 0

        for entry in entries:
            folded_text = _fold(entry.treated_text)
            subtema_names = tuple(sub.nome for sub in entry.agent1.subtemas)
            entry_text_spans: list[tuple[int, int]] = []
            for pattern in patterns:
                for match in pattern.finditer(folded_text):
                    span = (match.start(), match.end())
                    if span not in entry_text_spans:
                        entry_text_spans.append(span)

            for start, end in sorted(entry_text_spans):
                text_mentions += 1
                records_with_mention.add(entry.record_id)
                ctx_start = max(0, start - 60)
                ctx_end = min(len(entry.treated_text), end + 60)
                evidences.append(
                    MentionEvidence(
                        record_id=entry.record_id,
                        recorded_at=entry.recorded_at,
                        match_source="treated_text",
                        quote=entry.treated_text[ctx_start:ctx_end],
                        start_char=ctx_start,
                        end_char=ctx_end,
                        macro_tema=entry.agent1.macro_tema_validado.value,
                        subtemas=subtema_names,
                    )
                )

            norm_query = _fold(clean_term)
            for sub in entry.agent1.subtemas:
                sub_hit = _word_pattern(norm_query).search(_fold(sub.nome)) is not None
                if not sub_hit and not entry_text_spans:
                    sub_hit = _word_pattern(norm_query).search(_fold(sub.descricao)) is not None
                if sub_hit:
                    subtema_mentions += 1
                    records_with_mention.add(entry.record_id)
                    if not entry_text_spans and sub.evidencias:
                        first_ev = sub.evidencias[0]
                        evidences.append(
                            MentionEvidence(
                                record_id=entry.record_id,
                                recorded_at=entry.recorded_at,
                                match_source="agent1_subtema",
                                quote=first_ev.quote_text,
                                start_char=max(0, first_ev.start_char),
                                end_char=max(0, first_ev.end_char),
                                macro_tema=entry.agent1.macro_tema_validado.value,
                                subtemas=subtema_names,
                            )
                        )

        # Quando há menção literal no texto, ela é a contagem primária; subtemas
        # complementam se o termo só foi capturado na anotação estruturada.
        total_mentions = text_mentions if text_mentions > 0 else subtema_mentions
        return MentionCountResult(
            patient_id=patient_id,
            term=clean_term,
            treated_term=treated_term,
            start_at=start_at,
            end_at=end_at,
            total_records_in_period=len(entries),
            records_with_mention=len(records_with_mention),
            text_mentions=text_mentions,
            subtema_mentions=subtema_mentions,
            total_mentions=total_mentions,
            evidences=tuple(evidences),
        )

    def aggregate_period(
        self,
        patient_id: str,
        *,
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
    ) -> PeriodSummaryResult:
        """Calcula estatísticas longitudinais determinísticas a partir do JSON do Agente 1."""
        entries = self.store.list_entries(patient_id, start_at=start_at, end_at=end_at)
        if not entries:
            return PeriodSummaryResult(
                patient_id=patient_id, start_at=start_at, end_at=end_at, total_records=0
            )
        themes = Counter(e.agent1.macro_tema_validado.value for e in entries)
        sentiments = Counter(e.agent1.sentimento_predominante.value for e in entries)
        avg_pol = round(sum(e.agent1.score_polaridade for e in entries) / len(entries), 4)
        risk_ids = tuple(
            e.record_id for e in entries if e.agent1.indicio_textual_risco.value == "presente"
        )

        sub_bucket: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"count": 0, "polarities": [], "sentiments": []}
        )
        for entry in entries:
            for sub in entry.agent1.subtemas:
                key = sub.nome.strip()
                sub_bucket[key]["count"] += 1
                sub_bucket[key]["polarities"].append(entry.agent1.score_polaridade)
                sub_bucket[key]["sentiments"].append(entry.agent1.sentimento_predominante.value)

        top_subtemas = tuple(
            SubtemaAggregate(
                nome=nome,
                ocorrencias=data["count"],
                polaridade_media=round(sum(data["polarities"]) / len(data["polarities"]), 3),
                sentimento_predominante=Counter(data["sentiments"]).most_common(1)[0][0],
            )
            for nome, data in sorted(
                sub_bucket.items(), key=lambda item: (-item[1]["count"], item[0].casefold())
            )[:10]
        )
        return PeriodSummaryResult(
            patient_id=patient_id,
            start_at=start_at,
            end_at=end_at,
            total_records=len(entries),
            theme_counts=dict(themes),
            sentiment_counts=dict(sentiments),
            avg_polarity=avg_pol,
            top_subtemas=top_subtemas,
            risk_record_ids=risk_ids,
        )

    def search_diary_rag(
        self,
        patient_id: str,
        question: str,
        *,
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
        top_k: int = 5,
        backend: Literal["bm25", "e5"] = "bm25",
        embedding_model_path: str | Path | None = None,
        min_score: float | None = None,
    ) -> list[Evidence]:
        """Executa busca RAG nos relatos tratados do paciente no período."""
        entries = self.store.list_entries(patient_id, start_at=start_at, end_at=end_at)
        if not entries or not question.strip():
            return []
        records = [entry.to_diary_record() for entry in entries]
        retriever = Retriever(
            backend=backend,
            model_path=embedding_model_path,
            min_score=min_score,
        )
        return retriever.search(records, question, top_k=top_k)


def _word_pattern(folded_term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(folded_term)}(?!\w)")
