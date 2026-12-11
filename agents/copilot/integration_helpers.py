"""Funções puras de validação, transformação e seleção de evidências do Copiloto."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from .contracts import Query
from .integration import display_theme, topic_evidence

_ALLOWED_PERIOD_DAYS = {"all", "7", "14", "30", "90"}
_REPROCESS_PATTERN = re.compile(
    r"(?:/reprocessar|(?:reprocesse|reprocessar|analise de novo) (?:o )?diário)"
    r"\s+([a-zA-Z0-9_-]+)[.!?]?",
    flags=re.IGNORECASE,
)


def is_uuid4(value: Any) -> bool:
    try:
        return UUID(value).version == 4
    except (TypeError, ValueError):
        return False


def trusted_patient_key(value: Any, allowed_aliases: Collection[str]) -> str:
    """Resolve o escopo fornecido pelo servidor; aliases fixos ou UUIDv4."""
    if not isinstance(value, str):
        raise TypeError("Paciente fora da carteira autorizada")
    if value in allowed_aliases:
        return value
    try:
        patient_id = UUID(value)
    except ValueError:
        raise ValueError("Paciente fora da carteira autorizada") from None
    if patient_id.version != 4:
        raise ValueError("Paciente fora da carteira autorizada")
    return str(patient_id)


def build_period_query(
    patient_id: str,
    payload: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> Query:
    days = payload.get("days", "all")
    if str(days) not in _ALLOWED_PERIOD_DAYS:
        raise ValueError("Período inválido")
    reference = now if now is not None else datetime.now(UTC)
    return Query(
        patient_id=patient_id,
        question="listar",
        start_at=reference - timedelta(days=int(days)) if days != "all" else None,
        end_at=reference if days != "all" else None,
    )


def build_tool_catalog(tools: Mapping[str, str]) -> list[dict[str, str]]:
    return [
        {"command": f"/{name}", "description": description}
        for name, description in tools.items()
        if name != "esclarecer"
    ]


def infer_input_type(record: Any, saved: Any) -> str:
    if record.input_type is not None:
        return record.input_type
    return "audio" if saved and saved.output.modalidade == "audio" else "text"


def split_report_text(text: str, max_length: int = 19500) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_length, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
            if boundary > start + max_length // 2:
                end = boundary + 1
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start = end
    return chunks


def build_report_entries(
    reports: Iterable[Mapping[str, Any]],
    query: Query,
    *,
    split_fn: Callable[[str], list[str]] = split_report_text,
) -> list[dict[str, Any]]:
    report_entries: list[dict[str, Any]] = []
    for report in reports:
        try:
            uploaded_at = datetime.fromisoformat(str(report.get("uploadedAt", "")))
        except ValueError:
            continue
        if query.start_at and uploaded_at < query.start_at:
            continue
        if query.end_at and uploaded_at > query.end_at:
            continue
        source_title = (
            f"Relat\u00f3rio p\u00f3s-consulta: {report.get('fileName', 'PDF')}"
        )[:200]
        report_entries.extend(
            {
                "id": f"{report['id']}-{index + 1}",
                "text": chunk,
                "created_at": uploaded_at.isoformat(),
                "input_type": "relatorio pos-consulta",
                "source_title": source_title,
            }
            for index, chunk in enumerate(split_fn(report["extractedText"]))
        )
    return report_entries


def count_themes(
    records: Iterable[tuple[Any, Any]],
    *,
    display_theme_fn: Callable[[Any], str] = display_theme,
) -> dict[str, int]:
    return dict(
        Counter(
            display_theme_fn(record.classification.primary_theme)
            for record, _ in records
            if record.classification.status == "ok"
        )
    )


def select_summary_evidence(
    eligible: Iterable[Any],
    analyzed_records: Iterable[tuple[Any, Any]],
    limit: int,
    *,
    evidence_fn: Callable[..., list[Any]] = topic_evidence,
) -> list[Any]:
    allowed = {record.record_id for record in eligible}
    topics: dict[str, dict[str, Any]] = {}
    for record, analysis in analyzed_records:
        if record.record_id not in allowed or analysis is None:
            continue
        for topic in analysis.output.subtemas:
            excerpts = evidence_fn(record, analysis, topic.nome)
            if excerpts:
                topics.setdefault(topic.nome.casefold(), {}).setdefault(
                    record.record_id, excerpts[0],
                )
    selected = []
    seen = set()
    for excerpts in sorted(topics.values(), key=len, reverse=True):
        for item in reversed(list(excerpts.values())):
            if item.chunk_id in seen:
                continue
            selected.append(item)
            seen.add(item.chunk_id)
            break
        if len(selected) == limit:
            break
    return selected


def select_topic_evidence(
    records: Iterable[tuple[Any, Any]],
    payload: Mapping[str, Any],
    topic: str,
    *,
    evidence_fn: Callable[..., list[Any]] = topic_evidence,
) -> list[Any]:
    return [
        ev
        for record, saved in records
        if saved
        and record.record_id == payload.get("record_id")
        and record.representation_id == payload.get("representation_id")
        and str(saved.output.entry_id) == payload.get("entry_id")
        for ev in evidence_fn(record, saved, topic)
        if (ev.start_char, ev.end_char)
        == (payload.get("start_char"), payload.get("end_char"))
    ]


def parse_reprocess_record_id(raw: str, payload: Mapping[str, Any]) -> str | None:
    if record_id := payload.get("record_id"):
        return record_id
    target = _REPROCESS_PATTERN.fullmatch(raw)
    return target.group(1) if target else None
