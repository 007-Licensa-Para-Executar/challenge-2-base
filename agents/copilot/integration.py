"""Processamento e leitura compartilhados pelo diário, roda e chat."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from agents.extractor.contracts import Agent1Output, MacroTema
from data.taxonomy import SAFEGUARD_CLASS, remap_legacy_label

from .contracts import DiaryRecord, Evidence, Query, ThemePrediction
from .storage import ProtectedDiaryStore, _timestamp


def display_theme(theme: str | None) -> str:
    return SAFEGUARD_CLASS if theme is None else remap_legacy_label(theme)


class StoredAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1.0.0"] = "1.0.0"
    source: Literal["ollama"] = "ollama"
    record_id: str
    representation_id: str
    output: Agent1Output
    classification: ThemePrediction | None = None


def wheel_output(record: DiaryRecord, analysis: StoredAnalysis) -> dict:
    output = analysis.output.model_copy(update={
        "macro_tema_validado": MacroTema(display_theme(record.classification.primary_theme)),
        "created_at": record.recorded_at,
    })
    return output.model_dump(mode="json")


def validate_analysis(record: DiaryRecord, analysis: StoredAnalysis) -> None:
    if (
        record.schema_version != "2.0.0"
        or record.record_id != analysis.record_id
        or record.representation_id != analysis.representation_id
        or record.patient_id != analysis.output.patient_id
        or record.classification.primary_theme != analysis.output.macro_tema_validado
        or (analysis.classification is not None and record.classification != analysis.classification)
    ):
        raise ValueError("Vínculo da análise inválido")
    for topic in analysis.output.subtemas:
        for span in topic.evidencias:
            if (
                not 0 <= span.start_char < span.end_char <= len(record.analysis_text)
                or record.analysis_text[span.start_char:span.end_char] != span.quote_text
            ):
                raise ValueError("Citação da análise inválida")


class IntegratedStore(ProtectedDiaryStore):
    recovery_table = "protected_analysis_recovery"

    def set_analysis_status(
        self, record: DiaryRecord, status: str, error_code: str | None = None
    ) -> None:
        if status not in {"pending", "failed", "ready"}:
            raise ValueError("Status de análise inválido")
        code = error_code if isinstance(error_code, str) and re.fullmatch(
            r"[a-z][a-z0-9_]{0,63}", error_code
        ) else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {self.recovery_table} ("
                "patient_id TEXT NOT NULL, record_id TEXT NOT NULL, "
                "representation_id TEXT NOT NULL, status TEXT NOT NULL, "
                "error_code TEXT, updated_at TEXT NOT NULL, "
                "PRIMARY KEY(patient_id, record_id, representation_id))"
            )
            db.execute(
                f"INSERT INTO {self.recovery_table} VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(patient_id, record_id, representation_id) DO UPDATE SET "
                "status=excluded.status, error_code=excluded.error_code, "
                "updated_at=excluded.updated_at",
                (
                    record.patient_id, record.record_id, record.representation_id,
                    status, code, datetime.now(UTC).isoformat(),
                ),
            )

    def get_analysis_status(self, record: DiaryRecord) -> dict:
        if not self.db_path.exists():
            return {"status": "pending", "error_code": None}
        with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (self.recovery_table,),
            ).fetchone()
            if not exists:
                return {"status": "pending", "error_code": None}
            row = db.execute(
                f"SELECT status, error_code FROM {self.recovery_table} "
                "WHERE patient_id=? AND record_id=? AND representation_id=?",
                (record.patient_id, record.record_id, record.representation_id),
            ).fetchone()
        return {"status": row[0], "error_code": row[1]} if row else {
            "status": "pending", "error_code": None,
        }

    def patient_ids(self) -> list[str]:
        """Return stored scopes for internal recovery; callers still authorize reads."""
        if not self.db_path.exists():
            return []
        with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (self.table,)
            ).fetchone()
            if not exists:
                return []
            return [row[0] for row in db.execute(
                f"SELECT DISTINCT patient_id FROM {self.table} ORDER BY patient_id"
            )]

    def next_recovery_patient_ids(self, limit: int = 1) -> list[str]:
        if not 1 <= limit <= 10:
            raise ValueError("Limite de recuperação inválido")
        patient_ids = self.patient_ids()
        if not patient_ids:
            return []
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS protected_recovery_cursor ("
                "name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            row = db.execute(
                "SELECT value FROM protected_recovery_cursor WHERE name='patient_id'"
            ).fetchone()
            last = row[0] if row else ""
            rotated = [item for item in patient_ids if item > last]
            rotated.extend(item for item in patient_ids if item <= last)
            selected = rotated[:limit]
            db.execute(
                "INSERT INTO protected_recovery_cursor(name, value) VALUES ('patient_id', ?) "
                "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                (selected[-1],),
            )
            return selected

    def presentation(self, patient_id: str, *, include_report_text: bool = False) -> dict:
        result = {"reports": [], "annotations": []}
        if not self.db_path.exists():
            return result
        with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='demo_presentation'"
            ).fetchone():
                return result
            for kind, payload in db.execute(
                "SELECT kind, doc FROM demo_presentation WHERE patient_id = ? ORDER BY rowid DESC",
                (patient_id,),
            ):
                document = json.loads(payload)
                if kind == "reports" and not include_report_text:
                    document.pop("extractedText", None)
                result[kind].append(document)
        return result

    def report_texts(self, patient_id: str) -> list[dict]:
        return [
            report
            for report in self.presentation(patient_id, include_report_text=True)["reports"]
            if isinstance(report.get("extractedText"), str) and report["extractedText"].strip()
        ]

    def edit_presentation(self, patient_id: str, action: str, payload: dict) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS demo_presentation ("
                "patient_id TEXT, kind TEXT, item_id TEXT, doc TEXT NOT NULL, "
                "PRIMARY KEY(patient_id, kind, item_id))"
            )
            if action == "remove_report":
                db.execute(
                    "DELETE FROM demo_presentation WHERE patient_id = ? AND kind = 'reports' "
                    "AND item_id = ?", (patient_id, payload["reportId"]),
                )
                return
            now = datetime.now(UTC)
            if action == "add_report":
                name = payload["fileName"].strip()
                if not name or Path(name).suffix.lower() not in {".pdf", ".doc", ".docx", ".txt"}:
                    raise ValueError("Formato de relatório inválido")
                key = f"relatorio-{uuid4()}"
                kind = "reports"
                doc = {
                    "id": key, "fileName": name[:180], "fileSize": max(0, int(payload.get("fileSize", 0))),
                    "mimeType": str(payload.get("mimeType", ""))[:120],
                    "notes": str(payload.get("notes", ""))[:1000],
                    "extractedText": (
                        str(payload.get("extractedText", ""))[:500000]
                        if Path(name).suffix.lower() == ".pdf" else ""
                    ),
                    "uploadedAt": now.isoformat(), "status": "concluido", "progress": 100,
                }
            elif action == "annotate_subtopic":
                theme = payload["macroTema"]
                original = payload["originalName"]
                display = payload["displayName"].strip()
                if not display or not any(
                    display_theme(record.classification.primary_theme) == theme
                    and analysis and any(item.nome == original for item in analysis.output.subtemas)
                    for record, analysis in self.analyses(Query(patient_id=patient_id, question="listar"))
                ):
                    raise ValueError("Subtema indisponível")
                key = json.dumps([theme, original], ensure_ascii=False)
                kind = "annotations"
                doc = {
                    "macro_tema": theme, "original_name": original, "display_name": display[:80],
                    "clinical_note": str(payload.get("clinicalNote", ""))[:600],
                    "updated_at": int(now.timestamp() * 1000),
                }
            else:
                raise ValueError("Operação de apresentação inválida")
            db.execute(
                "INSERT INTO demo_presentation VALUES (?, ?, ?, ?) "
                "ON CONFLICT(patient_id, kind, item_id) DO UPDATE SET doc = excluded.doc",
                (patient_id, kind, key, json.dumps(doc, ensure_ascii=False)),
            )

    def publish(self, record: DiaryRecord, output: Agent1Output) -> StoredAnalysis:
        analysis = StoredAnalysis(
            record_id=record.record_id, representation_id=record.representation_id,
            output=output, classification=record.classification,
        )
        validate_analysis(record, analysis)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            changed = db.execute(
                "UPDATE protected_diary_records SET record_json = json_set(record_json, "
                "'$.classification', json(?), '$.input_type', "
                "coalesce(?, json_extract(record_json, '$.input_type'))) "
                "WHERE patient_id = ? AND record_id = ? AND recorded_at = ? "
                "AND json_extract(record_json, '$.representation_id') = ? "
                "AND json_extract(record_json, '$.treated_text') = ?",
                (record.classification.model_dump_json(), record.input_type,
                 record.patient_id, record.record_id, _timestamp(record.recorded_at),
                 record.representation_id, record.analysis_text),
            ).rowcount
            if changed != 1:
                raise ValueError("Representação indisponível durante o reprocessamento")
            db.execute(
                "CREATE TABLE IF NOT EXISTS diary_analyses ("
                "patient_id TEXT NOT NULL, record_id TEXT NOT NULL, entry_id TEXT NOT NULL, "
                "analysis_json TEXT NOT NULL, PRIMARY KEY(patient_id, record_id, entry_id))"
            )
            db.execute(
                "INSERT INTO diary_analyses VALUES (?, ?, ?, ?)",
                (record.patient_id, record.record_id, str(output.entry_id),
                 analysis.model_dump_json()),
            )
        return analysis

    def analyses(self, query: Query) -> list[tuple[DiaryRecord, StoredAnalysis | None]]:
        if not self.db_path.exists():
            return []
        with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            records = super().list_records(query)
            if not records:
                return []
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='diary_analyses'"
            ).fetchone()
            rows = db.execute(
                "SELECT record_id, entry_id, analysis_json FROM diary_analyses "
                "WHERE patient_id = ? ORDER BY rowid", (query.patient_id,),
            ).fetchall() if exists else []
        latest = {record_id: (entry_id, raw) for record_id, entry_id, raw in rows}
        result = []
        for record in records:
            saved = None
            if row := latest.get(record.record_id):
                entry_id, raw = row
                saved = StoredAnalysis.model_validate_json(raw)
                if str(saved.output.entry_id) != entry_id:
                    raise ValueError("Identificador de análise inconsistente")
                validate_analysis(record, saved)
            result.append((record, saved))
        return result


def topic_evidence(
    record: DiaryRecord, analysis: StoredAnalysis, topic: str,
) -> list[Evidence]:
    return [
        Evidence(
            chunk_id=f"{record.evidence_key}:{span.start_char}:{span.end_char}",
            record_id=record.record_id, patient_id=record.patient_id,
            representation_id=record.representation_id, recorded_at=record.recorded_at,
            source_title=record.source_title, quote=span.quote_text,
            start_char=span.start_char, end_char=span.end_char, score=0,
            entry_id=analysis.output.entry_id,
        )
        for item in analysis.output.subtemas if item.nome.casefold() == topic.casefold()
        for span in item.evidencias
    ]
