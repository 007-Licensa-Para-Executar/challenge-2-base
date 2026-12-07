"""Persistência de originais sintéticos, separada da tabela legada de extrações."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .contracts import DiaryRecord, Query, StoredAnalysis


class DuplicateRecordError(ValueError):
    """O identificador já existe; o original não foi sobrescrito."""


class DuplicateAnalysisError(ValueError):
    """O identificador da execução já existe com outro conteúdo."""


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


class DiaryStore:
    """Armazena registros e consulta um único paciente por intervalo inclusivo.

    ``patient_id`` é contexto de consulta, não um mecanismo de autenticação.
    A autorização da profissional deve ser estabelecida pela aplicação.
    """

    table = "diary_records"
    version = "1.0.0"
    primary_key = "record_id"

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path).expanduser()

    @staticmethod
    def _created_at(record: DiaryRecord) -> datetime:
        created_at = getattr(record, "created_at", None)
        return created_at if created_at is not None else record.recorded_at

    def save(self, record: DiaryRecord) -> None:
        if record.schema_version != self.version:
            raise ValueError("Representação incompatível com a base")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        created_ts = _timestamp(self._created_at(record))
        try:
            with closing(sqlite3.connect(self.db_path)) as conn, conn:
                conn.execute(
                    f"CREATE TABLE IF NOT EXISTS {self.table} ("
                    "record_id TEXT NOT NULL, patient_id TEXT NOT NULL, "
                    "recorded_at TEXT NOT NULL, created_at TEXT, record_json TEXT NOT NULL, "
                    f"PRIMARY KEY ({self.primary_key}))"
                )
                columns = {
                    row[1] for row in conn.execute(f"PRAGMA table_info({self.table})").fetchall()
                }
                if "created_at" not in columns:
                    conn.execute(f"ALTER TABLE {self.table} ADD COLUMN created_at TEXT")
                conn.execute(
                    f"CREATE INDEX IF NOT EXISTS {self.table}_patient_time "
                    f"ON {self.table}(patient_id, created_at, recorded_at, record_id)"
                )
                conn.execute(
                    f"INSERT INTO {self.table} VALUES (?, ?, ?, ?, ?)",
                    (
                        record.record_id,
                        record.patient_id,
                        _timestamp(record.recorded_at),
                        created_ts,
                        record.model_dump_json(
                            exclude={"treated_text", "representation_id", "detector_version"}
                            if self.version == "1.0.0"
                            else {"original_text"}
                        ),
                    ),
                )
        except sqlite3.IntegrityError:
            raise DuplicateRecordError("record_id já existe; registro não alterado") from None

    def list_records(self, query: Query) -> list[DiaryRecord]:
        if not self.db_path.exists():
            return []
        # URI keeps paths containing spaces/accents portable and prevents creation/writes.
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            return self._list_records(conn, query)

    def _list_records(self, conn: sqlite3.Connection, query: Query) -> list[DiaryRecord]:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (self.table,)
        ).fetchone():
            return []
        columns = {
            row[1] for row in conn.execute(f"PRAGMA table_info({self.table})").fetchall()
        }
        time_expr = (
            "COALESCE(created_at, recorded_at)" if "created_at" in columns else "recorded_at"
        )
        select_cols = (
            "record_id, recorded_at, COALESCE(created_at, recorded_at), record_json"
            if "created_at" in columns
            else "record_id, recorded_at, recorded_at, record_json"
        )
        clauses = ["patient_id = ?"]
        params: list[str] = [query.patient_id]
        if query.start_at is not None:
            clauses.append(f"{time_expr} >= ?")
            params.append(_timestamp(query.start_at))
        if query.end_at is not None:
            clauses.append(f"{time_expr} <= ?")
            params.append(_timestamp(query.end_at))
        rows = conn.execute(
            f"SELECT {select_cols} FROM {self.table} WHERE "
            + " AND ".join(clauses)
            + f" ORDER BY {time_expr}, record_id",
            params,
        ).fetchall()
        result = []
        for record_id, recorded_at, created_at_col, payload in rows:
            record = DiaryRecord.model_validate_json(payload)
            expected_created_at = _timestamp(self._created_at(record))
            if (
                record.schema_version != self.version
                or record.patient_id != query.patient_id
                or record.record_id != record_id
                or _timestamp(record.recorded_at) != recorded_at
                or expected_created_at != created_at_col
            ):
                raise ValueError("Metadados persistidos inconsistentes")
            result.append(record)
        return result


class ProtectedDiaryStore(DiaryStore):
    """Stores protected diary records and versioned Agent 1 analyses separately."""

    table = "protected_diary_records"
    version = "2.0.0"
    primary_key = "patient_id, record_id"
    representations_table = "protected_diary_representations"
    analyses_table = "protected_diary_analyses"

    def save(self, record: DiaryRecord) -> None:
        if record.schema_version != self.version:
            raise ValueError("Representação incompatível com a base")
        if record.original_text is not None:
            raise ValueError("A base protegida aceita somente DiaryRecord 2.0.0")
        if record.agent1_output is not None:
            raise ValueError("Persista Agent1Output separadamente como StoredAnalysis")
        if not record.representation_id or not record.detector_version:
            raise ValueError("Proveniência da representação tratada ausente")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            self._create_protected_tables(conn)
            existing = conn.execute(
                f"SELECT record_json FROM {self.table} WHERE patient_id=? AND record_id=?",
                (record.patient_id, record.record_id),
            ).fetchone()
            if existing is not None:
                previous = DiaryRecord.model_validate_json(existing[0])
                if (
                    previous.recorded_at != record.recorded_at
                    or previous.source_entry_id != record.source_entry_id
                ):
                    raise ValueError("A identidade ou data do diário não pode ser alterada")
                if previous.agent1_output is not None:
                    raise ValueError(
                        "Registro legado com análise embutida; migração explícita necessária"
                    )

            representation = conn.execute(
                f"SELECT treated_text, detector_version FROM {self.representations_table} "
                "WHERE patient_id=? AND record_id=? AND representation_id=?",
                (record.patient_id, record.record_id, record.representation_id),
            ).fetchone()
            if representation is not None and representation != (
                record.treated_text,
                record.detector_version,
            ):
                raise ValueError("representation_id já está vinculado a outro conteúdo")
            conn.execute(
                f"INSERT OR IGNORE INTO {self.representations_table} "
                "(patient_id, record_id, representation_id, detector_version, treated_text, "
                "is_current) VALUES (?, ?, ?, ?, ?, 0)",
                (
                    record.patient_id,
                    record.record_id,
                    record.representation_id,
                    record.detector_version,
                    record.treated_text,
                ),
            )
            conn.execute(
                f"UPDATE {self.representations_table} SET is_current=0 "
                "WHERE patient_id=? AND record_id=?",
                (record.patient_id, record.record_id),
            )
            conn.execute(
                f"UPDATE {self.representations_table} SET is_current=1 "
                "WHERE patient_id=? AND record_id=? AND representation_id=?",
                (record.patient_id, record.record_id, record.representation_id),
            )
            values = (
                record.record_id,
                record.patient_id,
                _timestamp(record.recorded_at),
                _timestamp(self._created_at(record)),
                record.model_dump_json(exclude={"original_text"}),
            )
            if existing is None:
                conn.execute(
                    f"INSERT INTO {self.table} "
                    "(record_id, patient_id, recorded_at, created_at, record_json) "
                    "VALUES (?, ?, ?, ?, ?)",
                    values,
                )
            else:
                conn.execute(
                    f"UPDATE {self.table} SET recorded_at=?, created_at=?, record_json=? "
                    "WHERE patient_id=? AND record_id=?",
                    (
                        values[2],
                        values[3],
                        values[4],
                        record.patient_id,
                        record.record_id,
                    ),
                )

    def save_analysis(self, analysis: StoredAnalysis) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            self._create_protected_tables(conn)
            row = conn.execute(
                f"SELECT record_json FROM {self.table} WHERE patient_id=? AND record_id=?",
                (analysis.patient_id, analysis.record_id),
            ).fetchone()
            if row is None:
                raise ValueError("DiaryRecord ausente para StoredAnalysis")
            record = DiaryRecord.model_validate_json(row[0])
            if (
                record.schema_version != self.version
                or record.source_entry_id != analysis.source_entry_id
                or record.source_version != analysis.source_version
                or record.record_id != analysis.record_id
                or record.patient_id != analysis.patient_id
            ):
                raise ValueError("StoredAnalysis incompatível com o DiaryRecord")
            representation = conn.execute(
                f"SELECT treated_text, detector_version FROM {self.representations_table} "
                "WHERE patient_id=? AND record_id=? AND representation_id=?",
                (analysis.patient_id, analysis.record_id, analysis.representation_id),
            ).fetchone()
            if representation is None or representation[1] != analysis.detector_version:
                raise ValueError("Representação da análise ausente ou divergente")
            self._validate_analysis_text(analysis, representation[0])
            payload = analysis.model_dump_json()
            existing = conn.execute(
                f"SELECT analysis_json FROM {self.analyses_table} "
                "WHERE patient_id=? AND record_id=? AND entry_id=?",
                (analysis.patient_id, analysis.record_id, str(analysis.entry_id)),
            ).fetchone()
            if existing is not None:
                if StoredAnalysis.model_validate_json(existing[0]) == analysis:
                    return
                raise DuplicateAnalysisError("entry_id já existe com outra análise")
            conn.execute(
                f"INSERT INTO {self.analyses_table} "
                "(patient_id, record_id, entry_id, representation_id, created_at, analysis_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    analysis.patient_id,
                    analysis.record_id,
                    str(analysis.entry_id),
                    analysis.representation_id,
                    _timestamp(analysis.created_at),
                    payload,
                ),
            )

    def list_analyses(self, patient_id: str, record_id: str) -> list[StoredAnalysis]:
        if not self.db_path.exists():
            return []
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (self.analyses_table,),
            ).fetchone():
                return []
            rows = conn.execute(
                f"SELECT entry_id, representation_id, created_at, analysis_json "
                f"FROM {self.analyses_table} WHERE patient_id=? AND record_id=? "
                "ORDER BY created_at, entry_id",
                (patient_id, record_id),
            ).fetchall()
            record_row = conn.execute(
                f"SELECT record_json FROM {self.table} WHERE patient_id=? AND record_id=?",
                (patient_id, record_id),
            ).fetchone()
            if record_row is None:
                raise ValueError("DiaryRecord ausente para StoredAnalysis")
            record = DiaryRecord.model_validate_json(record_row[0])
            if (
                record.schema_version != self.version
                or record.patient_id != patient_id
                or record.record_id != record_id
            ):
                raise ValueError("Vínculo de StoredAnalysis inconsistente")
            results = []
            for entry_id, representation_id, created_at, payload in rows:
                analysis = StoredAnalysis.model_validate_json(payload)
                if (
                    analysis.patient_id != patient_id
                    or analysis.record_id != record_id
                    or str(analysis.entry_id) != entry_id
                    or analysis.representation_id != representation_id
                    or _timestamp(analysis.created_at) != created_at
                ):
                    raise ValueError("Metadados de StoredAnalysis inconsistentes")
                representation = conn.execute(
                    f"SELECT treated_text, detector_version FROM {self.representations_table} "
                    "WHERE patient_id=? AND record_id=? AND representation_id=?",
                    (patient_id, record_id, representation_id),
                ).fetchone()
                if (
                    representation is None
                    or analysis.detector_version != representation[1]
                    or analysis.source_entry_id != record.source_entry_id
                ):
                    raise ValueError("Representação de StoredAnalysis inconsistente")
                self._validate_analysis_text(analysis, representation[0])
                results.append(analysis)
            return results

    def latest_analysis(self, patient_id: str, record_id: str) -> StoredAnalysis | None:
        if not self.db_path.exists():
            return None
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            row = conn.execute(
                f"SELECT record_json FROM {self.table} WHERE patient_id=? AND record_id=?",
                (patient_id, record_id),
            ).fetchone()
            representations_exist = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (self.representations_table,),
            ).fetchone()
            if row is not None and representations_exist:
                record = DiaryRecord.model_validate_json(row[0])
                representation = conn.execute(
                    f"SELECT treated_text, detector_version, is_current "
                    f"FROM {self.representations_table} "
                    "WHERE patient_id=? AND record_id=? AND representation_id=?",
                    (patient_id, record_id, record.representation_id),
                ).fetchone()
                if (
                    record.patient_id != patient_id
                    or record.record_id != record_id
                    or representation != (record.treated_text, record.detector_version, 1)
                ):
                    raise ValueError("Representação ativa do DiaryRecord inconsistente")
        if row is None:
            return None
        current_record = DiaryRecord.model_validate_json(row[0])
        if current_record.patient_id != patient_id or current_record.record_id != record_id:
            raise ValueError("Vínculo do DiaryRecord inconsistente")
        analyses = self.list_analyses(patient_id, record_id)
        current = [
            item
            for item in analyses
            if item.representation_id == current_record.representation_id
            and item.source_version == current_record.source_version
        ]
        return current[-1] if current else None

    def list_records(self, query: Query) -> list[DiaryRecord]:
        records = super().list_records(query)
        if not records:
            return records
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        hydrated = []
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            representations_exist = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (self.representations_table,),
            ).fetchone()
            if not representations_exist:
                return records
            for record in records:
                representation = conn.execute(
                    f"SELECT treated_text, detector_version FROM {self.representations_table} "
                    "WHERE patient_id=? AND record_id=? AND representation_id=? AND is_current=1",
                    (record.patient_id, record.record_id, record.representation_id),
                ).fetchone()
                if representation != (record.treated_text, record.detector_version):
                    raise ValueError("Representação ativa do DiaryRecord inconsistente")
                analysis = self.latest_analysis(record.patient_id, record.record_id)
                if analysis is not None:
                    data = record.model_dump()
                    data["agent1_output"] = analysis.agent1_output
                    record = DiaryRecord.model_validate(data)
                hydrated.append(record)
        return hydrated

    def _create_protected_tables(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {self.table} ("
            "record_id TEXT NOT NULL, patient_id TEXT NOT NULL, "
            "recorded_at TEXT NOT NULL, created_at TEXT, record_json TEXT NOT NULL, "
            f"PRIMARY KEY ({self.primary_key}))"
        )
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS {self.table}_patient_time "
            f"ON {self.table}(patient_id, created_at, recorded_at, record_id)"
        )
        backfill_representations = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (self.representations_table,),
            ).fetchone()
            is None
        )
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {self.representations_table} ("
            "patient_id TEXT NOT NULL, record_id TEXT NOT NULL, representation_id TEXT NOT NULL, "
            "detector_version TEXT NOT NULL, treated_text TEXT NOT NULL, is_current INTEGER NOT NULL, "
            "PRIMARY KEY (patient_id, record_id, representation_id))"
        )
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {self.analyses_table} ("
            "patient_id TEXT NOT NULL, record_id TEXT NOT NULL, entry_id TEXT NOT NULL, "
            "representation_id TEXT NOT NULL, created_at TEXT NOT NULL, analysis_json TEXT NOT NULL, "
            "PRIMARY KEY (patient_id, record_id, entry_id))"
        )
        if backfill_representations:
            for (payload,) in conn.execute(f"SELECT record_json FROM {self.table}").fetchall():
                record = DiaryRecord.model_validate_json(payload)
                if (
                    record.schema_version != self.version
                    or record.original_text is not None
                    or not record.treated_text
                    or not record.representation_id
                    or not record.detector_version
                ):
                    raise ValueError("Registro protegido legado incompatível")
                conn.execute(
                    f"INSERT INTO {self.representations_table} "
                    "(patient_id, record_id, representation_id, detector_version, treated_text, "
                    "is_current) VALUES (?, ?, ?, ?, ?, 1)",
                    (
                        record.patient_id,
                        record.record_id,
                        record.representation_id,
                        record.detector_version,
                        record.treated_text,
                    ),
                )

    @staticmethod
    def _validate_analysis_text(analysis: StoredAnalysis, treated_text: str) -> None:
        if any(
            treated_text[evidence.start_char : evidence.end_char] != evidence.quote_text
            for subtopic in analysis.agent1_output.subtemas
            for evidence in subtopic.evidencias
        ):
            raise ValueError("Evidência de StoredAnalysis não corresponde à representação tratada")
