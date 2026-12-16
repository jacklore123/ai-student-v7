"""SQLite-backed V6 student and trajectory storage."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from uuid import uuid4

from ai_student.student.knowledge import (
    KnowledgeStateRecord,
    format_utc,
    next_review_at,
    parse_utc,
)
from ai_student.student.models import (
    SCHEMA_VERSION,
    StudentRecord,
    StudentStateRecord,
    ensure_json_object,
    normalize_data_origin,
)
from ai_student.trajectory.assessments import AssessmentRecord
from ai_student.trajectory.events import (
    LEARNING_EVENT_SCHEMA_VERSION,
    LearningEvent,
    StateSnapshot,
    StateTransition,
    normalize_timestamp,
    utc_now,
)


DATABASE_SCHEMA_VERSION = 3
REQUIRED_TABLES = (
    "students",
    "student_states",
    "learning_events",
    "state_transitions",
    "state_snapshots",
    "knowledge_points",
    "assessments",
    "model_versions",
)
V6_EXTENSION_TABLES = (
    "knowledge_states",
    "analysis_reports",
    "import_ledger",
    "app_settings",
)
ALL_TABLES = REQUIRED_TABLES + V6_EXTENSION_TABLES
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else PROJECT_ROOT
)
DEFAULT_DATABASE_PATH = RUNTIME_ROOT / "数据" / "v6" / "typlore.db"
_data_override = os.environ.get("TYPLORE_DATA_DIR")
if _data_override:
    DEFAULT_DATABASE_PATH = Path(_data_override) / "v6" / "typlore.db"
SCHEMA_PATH = (
    Path(getattr(sys, "_MEIPASS")) / "ai_student" / "storage" / "schema.sql"
    if getattr(sys, "frozen", False)
    else Path(__file__).with_name("schema.sql")
)


def default_database_path() -> Path:
    return DEFAULT_DATABASE_PATH


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load_json(value: str) -> Any:
    return json.loads(value)


class TyploreStore:
    """Small transaction-oriented facade over the V6 SQLite database."""

    def __init__(self, db_path: Optional[Path] = None, initialize: bool = True) -> None:
        self.db_path = Path(db_path or default_database_path()).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._connection = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = FULL")
            if initialize:
                self.initialize_database()

    def __enter__(self) -> "TyploreStore":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("database connection is closed")
        return self._connection

    @contextmanager
    def atomic(self):
        """Group several store calls into one durable transaction.

        Nested calls are safe: only the outermost block commits or rolls back.
        """

        with self._lock:
            outermost = self._tx_depth == 0
            if outermost:
                self.connection.execute("BEGIN IMMEDIATE")
            self._tx_depth += 1
            try:
                yield self
            except BaseException:
                self._tx_depth -= 1
                if outermost:
                    try:
                        self.connection.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            else:
                self._tx_depth -= 1
                if outermost:
                    self.connection.execute("COMMIT")

    def initialize_database(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._lock:
            current = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
            if current > DATABASE_SCHEMA_VERSION:
                raise RuntimeError(
                    "database schema is newer than this program: "
                    + str(current)
                )
            if 0 < current < DATABASE_SCHEMA_VERSION:
                backup = str(self.db_path) + ".pre_v" + str(current) + ".bak"
                if not Path(backup).exists():
                    self.connection.execute("VACUUM INTO ?", (backup,))
            self.connection.executescript(schema)
            self._apply_migrations(current)
            self.connection.execute(
                "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(DATABASE_SCHEMA_VERSION),),
            )
            self.connection.execute(
                "PRAGMA user_version = " + str(DATABASE_SCHEMA_VERSION)
            )

    def _table_columns(self, table: str) -> set:
        rows = self.connection.execute("PRAGMA table_info(" + table + ")").fetchall()
        return {row["name"] for row in rows}

    def _add_column_if_missing(
        self, table: str, column: str, definition: str
    ) -> None:
        if column not in self._table_columns(table):
            self.connection.execute(
                "ALTER TABLE " + table + " ADD COLUMN " + column + " " + definition
            )

    def _apply_migrations(self, current: int) -> None:
        """Idempotently upgrade known V6 databases to schema 3.

        ``schema.sql`` already creates the final shape for fresh databases.
        These ALTER statements make older V1/V2 databases compatible without
        rewriting their existing evidence tables.
        """

        if current < 3:
            self._add_column_if_missing(
                "learning_events",
                "start_time",
                "TEXT",
            )
            self._add_column_if_missing(
                "learning_events",
                "end_time",
                "TEXT",
            )
            self._add_column_if_missing(
                "learning_events",
                "duration_seconds",
                "REAL CHECK (duration_seconds IS NULL OR duration_seconds >= 0)",
            )
            self._add_column_if_missing(
                "learning_events",
                "data_source",
                "TEXT NOT NULL DEFAULT 'manual'",
            )
            for column, definition in (
                ("correctness", "INTEGER CHECK (correctness IN (0, 1))"),
                (
                    "understanding",
                    "REAL CHECK (understanding IS NULL OR understanding BETWEEN 0 AND 1)",
                ),
                (
                    "application",
                    "REAL CHECK (application IS NULL OR application BETWEEN 0 AND 1)",
                ),
                (
                    "transfer",
                    "REAL CHECK (transfer IS NULL OR transfer BETWEEN 0 AND 1)",
                ),
                (
                    "difficulty",
                    "REAL CHECK (difficulty IS NULL OR difficulty BETWEEN 0 AND 1)",
                ),
                (
                    "hints_used",
                    "INTEGER NOT NULL DEFAULT 0 CHECK (hints_used >= 0)",
                ),
                (
                    "attempts",
                    "INTEGER NOT NULL DEFAULT 1 CHECK (attempts >= 1)",
                ),
            ):
                self._add_column_if_missing("assessments", column, definition)
            for column, definition in (
                ("understanding", "REAL NOT NULL DEFAULT 0 CHECK (understanding BETWEEN 0 AND 1)"),
                ("application", "REAL NOT NULL DEFAULT 0 CHECK (application BETWEEN 0 AND 1)"),
                ("transfer", "REAL NOT NULL DEFAULT 0 CHECK (transfer BETWEEN 0 AND 1)"),
                (
                    "forgetting_level",
                    "REAL NOT NULL DEFAULT 0 CHECK (forgetting_level BETWEEN 0 AND 1)",
                ),
            ):
                self._add_column_if_missing("knowledge_states", column, definition)

    def validate_schema(self) -> Dict[str, Any]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            names = {row["name"] for row in rows}
            missing = [name for name in ALL_TABLES if name not in names]
            foreign_keys = self.connection.execute("PRAGMA foreign_keys").fetchone()[0]
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if missing:
            raise RuntimeError("missing tables: " + ", ".join(missing))
        if not foreign_keys:
            raise RuntimeError("SQLite foreign-key enforcement is disabled")
        return {
            "ok": True,
            "schema_version": int(version),
            "tables": list(REQUIRED_TABLES),
            "additional_tables": list(V6_EXTENSION_TABLES),
            "total_tables": len(ALL_TABLES),
            "foreign_keys": True,
        }

    def create_student(
        self,
        student_id: str,
        display_name: str,
        metadata: Optional[Dict[str, Any]] = None,
        status: str = "active",
        timestamp: Optional[str] = None,
    ) -> StudentRecord:
        now = normalize_timestamp(timestamp or utc_now())
        metadata = dict(metadata or {})
        record = StudentRecord(
            student_id=student_id.strip(),
            display_name=display_name.strip(),
            created_at=now,
            updated_at=now,
            status=status,
            metadata=metadata,
        )
        record.validate()
        with self._lock:
            try:
                self.connection.execute(
                    "INSERT INTO students("
                    "student_id, display_name, created_at, updated_at, status, "
                    "metadata_json, schema_version"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        record.student_id,
                        record.display_name,
                        record.created_at,
                        record.updated_at,
                        record.status,
                        _json(record.metadata),
                        record.schema_version,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("student already exists: " + record.student_id) from exc
        return record

    def get_student(self, student_id: str) -> Optional[StudentRecord]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM students WHERE student_id = ?", (student_id,)
            ).fetchone()
        if row is None:
            return None
        return StudentRecord(
            student_id=row["student_id"],
            display_name=row["display_name"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            status=row["status"],
            metadata=_load_json(row["metadata_json"]),
            schema_version=row["schema_version"],
        )

    def _require_student(self, student_id: str) -> None:
        if self.get_student(student_id) is None:
            raise ValueError("student does not exist: " + student_id)

    def write_learning_event(self, event: LearningEvent) -> LearningEvent:
        self._require_student(event.student_id)
        with self._lock:
            try:
                self.connection.execute(
                    "INSERT INTO learning_events("
                    "event_id, student_id, timestamp, day_index, session_id, "
                    "event_type, subject, knowledge_id, action, input_json, "
                    "observation_json, evidence_source, data_origin, "
                    "schema_version, recorded_at, start_time, end_time, "
                    "duration_seconds, data_source"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.event_id,
                        event.student_id,
                        event.timestamp,
                        int(event.day_index),
                        event.session_id,
                        event.event_type,
                        event.subject,
                        event.knowledge_id,
                        event.action,
                        _json(event.input),
                        _json(event.observation),
                        event.evidence_source,
                        event.data_origin,
                        event.schema_version,
                        event.recorded_at,
                        event.start_time,
                        event.end_time,
                        event.duration_seconds,
                        event.data_source,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("learning event could not be written: " + str(exc)) from exc
        return event

    def _event_from_row(self, row: sqlite3.Row) -> LearningEvent:
        return LearningEvent(
            event_id=row["event_id"],
            student_id=row["student_id"],
            timestamp=row["timestamp"],
            day_index=row["day_index"],
            session_id=row["session_id"],
            event_type=row["event_type"],
            subject=row["subject"],
            knowledge_id=row["knowledge_id"],
            action=row["action"],
            input=_load_json(row["input_json"]),
            observation=_load_json(row["observation_json"]),
            evidence_source=row["evidence_source"],
            data_origin=row["data_origin"],
            schema_version=row["schema_version"],
            recorded_at=row["recorded_at"],
            start_time=row["start_time"] if "start_time" in row.keys() else None,
            end_time=row["end_time"] if "end_time" in row.keys() else None,
            duration_seconds=(
                row["duration_seconds"] if "duration_seconds" in row.keys() else None
            ),
            data_source=row["data_source"] if "data_source" in row.keys() else "manual",
        )

    def query_events(
        self,
        student_id: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[LearningEvent]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if start is not None:
            clauses.append("timestamp >= ?")
            params.append(normalize_timestamp(start))
        if end is not None:
            clauses.append("timestamp <= ?")
            params.append(normalize_timestamp(end))
        if event_type is not None:
            clauses.append("event_type = ?")
            params.append(event_type)
        sql = (
            "SELECT * FROM learning_events WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp, recorded_at, event_id"
        )
        if limit is not None:
            if int(limit) < 1:
                raise ValueError("limit must be at least 1")
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [self._event_from_row(row) for row in rows]

    def get_current_state(self, student_id: str) -> Optional[StudentStateRecord]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM student_states WHERE student_id = ?", (student_id,)
            ).fetchone()
        if row is None:
            return None
        return StudentStateRecord(
            student_id=row["student_id"],
            state_version=row["state_version"],
            day_index=row["day_index"],
            state=_load_json(row["state_json"]),
            data_origin=row["data_origin"],
            source_schema_version=row["source_schema_version"],
            last_transition_id=row["last_transition_id"],
            updated_at=row["updated_at"],
        )

    def write_state_snapshot(
        self,
        student_id: str,
        state: Dict[str, Any],
        day_index: int,
        data_origin: str,
        source: str,
        source_schema_version: str,
        timestamp: Optional[str] = None,
        make_current: bool = False,
        transition_id: Optional[str] = None,
    ) -> StateSnapshot:
        self._require_student(student_id)
        ensure_json_object(state, "state")
        now = normalize_timestamp(timestamp or utc_now())
        snapshot = StateSnapshot(
            snapshot_id=uuid4().hex,
            student_id=student_id,
            timestamp=now,
            day_index=int(day_index),
            state=state,
            source=source,
            data_origin=normalize_data_origin(data_origin),
            transition_id=transition_id,
        )
        with self.atomic():
            self.connection.execute(
                "INSERT INTO state_snapshots("
                "snapshot_id, student_id, timestamp, day_index, state_json, "
                "source, data_origin, transition_id, created_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    snapshot.snapshot_id,
                    snapshot.student_id,
                    snapshot.timestamp,
                    snapshot.day_index,
                    _json(snapshot.state),
                    snapshot.source,
                    snapshot.data_origin,
                    snapshot.transition_id,
                    snapshot.created_at,
                    SCHEMA_VERSION,
                ),
            )
            if make_current:
                self._upsert_current_state(
                    student_id=student_id,
                    day_index=snapshot.day_index,
                    state=snapshot.state,
                    data_origin=snapshot.data_origin,
                    source_schema_version=source_schema_version,
                    timestamp=snapshot.timestamp,
                    transition_id=transition_id,
                )
        return snapshot

    def _upsert_current_state(
        self,
        student_id: str,
        day_index: int,
        state: Dict[str, Any],
        data_origin: str,
        source_schema_version: str,
        timestamp: str,
        transition_id: Optional[str],
    ) -> None:
        self.connection.execute(
            "INSERT INTO student_states("
            "student_id, state_version, day_index, state_json, data_origin, "
            "source_schema_version, last_transition_id, updated_at"
            ") VALUES (?, 1, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(student_id) DO UPDATE SET "
            "state_version = student_states.state_version + 1, "
            "day_index = excluded.day_index, "
            "state_json = excluded.state_json, "
            "data_origin = excluded.data_origin, "
            "source_schema_version = excluded.source_schema_version, "
            "last_transition_id = excluded.last_transition_id, "
            "updated_at = excluded.updated_at",
            (
                student_id,
                int(day_index),
                _json(state),
                data_origin,
                source_schema_version,
                transition_id,
                timestamp,
            ),
        )

    def record_state_transition(
        self,
        transition: StateTransition,
        create_snapshot: bool = True,
    ) -> Optional[StateSnapshot]:
        with self.atomic():
            self._require_student(transition.student_id)
            current = self.get_current_state(transition.student_id)
            if current is not None and _json(current.state) != _json(transition.before_state):
                raise ValueError("before_state does not match the current student state")
            trigger = self.connection.execute(
                "SELECT student_id FROM learning_events WHERE event_id = ?",
                (transition.trigger_event_id,),
            ).fetchone()
            if trigger is None:
                raise ValueError("trigger_event_id does not exist")
            if trigger["student_id"] != transition.student_id:
                raise ValueError("trigger event belongs to another student")
            self.connection.execute(
                "INSERT INTO state_transitions("
                "transition_id, student_id, trigger_event_id, "
                "before_state_json, after_state_json, evidence_json, "
                "update_method, model_version, confidence, timestamp"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    transition.transition_id,
                    transition.student_id,
                    transition.trigger_event_id,
                    _json(transition.before_state),
                    _json(transition.after_state),
                    _json(transition.evidence),
                    transition.update_method,
                    transition.model_version,
                    transition.confidence,
                    transition.timestamp,
                ),
            )
            self._upsert_current_state(
                student_id=transition.student_id,
                day_index=int(transition.after_state.get("day_index", 0)),
                state=transition.after_state,
                data_origin=normalize_data_origin(
                    transition.after_state.get("data_origin", "inferred")
                ),
                source_schema_version=str(
                    transition.after_state.get("schema_version", SCHEMA_VERSION)
                ),
                timestamp=transition.timestamp,
                transition_id=transition.transition_id,
            )
            snapshot = None
            if create_snapshot:
                snapshot = self._insert_transition_snapshot(transition)
            return snapshot

    def _insert_transition_snapshot(self, transition: StateTransition) -> StateSnapshot:
        snapshot = StateSnapshot(
            snapshot_id=uuid4().hex,
            student_id=transition.student_id,
            timestamp=transition.timestamp,
            day_index=int(transition.after_state.get("day_index", 0)),
            state=transition.after_state,
            source="state_transition",
            data_origin=normalize_data_origin(
                transition.after_state.get("data_origin", "inferred")
            ),
            transition_id=transition.transition_id,
        )
        self.connection.execute(
            "INSERT INTO state_snapshots("
            "snapshot_id, student_id, timestamp, day_index, state_json, "
            "source, data_origin, transition_id, created_at, schema_version"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                snapshot.snapshot_id,
                snapshot.student_id,
                snapshot.timestamp,
                snapshot.day_index,
                _json(snapshot.state),
                snapshot.source,
                snapshot.data_origin,
                snapshot.transition_id,
                snapshot.created_at,
                SCHEMA_VERSION,
            ),
        )
        return snapshot

    def query_snapshots(
        self,
        student_id: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
    ) -> List[StateSnapshot]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if start is not None:
            clauses.append("timestamp >= ?")
            params.append(normalize_timestamp(start))
        if end is not None:
            clauses.append("timestamp <= ?")
            params.append(normalize_timestamp(end))
        sql = (
            "SELECT * FROM state_snapshots WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp, created_at, snapshot_id"
        )
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            StateSnapshot(
                snapshot_id=row["snapshot_id"],
                student_id=row["student_id"],
                timestamp=row["timestamp"],
                day_index=row["day_index"],
                state=_load_json(row["state_json"]),
                source=row["source"],
                data_origin=row["data_origin"],
                transition_id=row["transition_id"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def upsert_knowledge_point(
        self,
        knowledge_id: str,
        subject: str,
        chapter: str,
        name: str,
        description: str = "",
        difficulty: float = 0.5,
        prerequisites: Optional[Iterable[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        data_origin: str = "inferred",
        timestamp: Optional[str] = None,
    ) -> None:
        now = normalize_timestamp(timestamp or utc_now())
        knowledge_id = knowledge_id.strip()
        if not knowledge_id:
            raise ValueError("knowledge_id must not be empty")
        if not subject.strip() or not name.strip():
            raise ValueError("subject and name must not be empty")
        if not 0.0 <= float(difficulty) <= 1.0:
            raise ValueError("difficulty must be between 0 and 1")
        origin = normalize_data_origin(data_origin)
        with self._lock:
            self.connection.execute(
                "INSERT INTO knowledge_points("
                "knowledge_id, subject, chapter, name, description, difficulty, "
                "prerequisites_json, metadata_json, data_origin, created_at, "
                "updated_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(knowledge_id) DO UPDATE SET "
                "subject = excluded.subject, chapter = excluded.chapter, "
                "name = excluded.name, description = excluded.description, "
                "difficulty = excluded.difficulty, "
                "prerequisites_json = excluded.prerequisites_json, "
                "metadata_json = excluded.metadata_json, "
                "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
                (
                    knowledge_id,
                    subject.strip(),
                    chapter.strip(),
                    name.strip(),
                    description.strip(),
                    float(difficulty),
                    _json(list(prerequisites or [])),
                    _json(dict(metadata or {})),
                    origin,
                    now,
                    now,
                    SCHEMA_VERSION,
                ),
            )

    def find_knowledge_id(
        self,
        subject: str,
        name: str,
        data_origins: Optional[Iterable[str]] = None,
    ) -> Optional[str]:
        clauses = ["subject = ?", "name = ?"]
        params: List[Any] = [subject.strip(), name.strip()]
        if data_origins is not None:
            origins = [normalize_data_origin(origin) for origin in data_origins]
            if not origins:
                return None
            clauses.append(
                "data_origin IN (" + ",".join("?" for _ in origins) + ")"
            )
            params.extend(origins)
        with self._lock:
            row = self.connection.execute(
                "SELECT knowledge_id FROM knowledge_points "
                "WHERE " + " AND ".join(clauses) +
                " ORDER BY updated_at LIMIT 1",
                params,
            ).fetchone()
        return row["knowledge_id"] if row else None

    def register_model_version(
        self,
        model_version: str,
        provider: str,
        model_name: str,
        purpose: str,
        metadata: Optional[Dict[str, Any]] = None,
        data_origin: str = "inferred",
        active: bool = True,
        timestamp: Optional[str] = None,
    ) -> None:
        if not all(
            item.strip()
            for item in (model_version, provider, model_name, purpose)
        ):
            raise ValueError("model version, provider, model name and purpose are required")
        with self._lock:
            self.connection.execute(
                "INSERT INTO model_versions("
                "model_version, provider, model_name, purpose, metadata_json, "
                "data_origin, created_at, active"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(model_version) DO UPDATE SET "
                "provider = excluded.provider, model_name = excluded.model_name, "
                "purpose = excluded.purpose, metadata_json = excluded.metadata_json, "
                "data_origin = excluded.data_origin, active = excluded.active",
                (
                    model_version.strip(),
                    provider.strip(),
                    model_name.strip(),
                    purpose.strip(),
                    _json(dict(metadata or {})),
                    normalize_data_origin(data_origin),
                    normalize_timestamp(timestamp or utc_now()),
                    1 if active else 0,
                ),
            )

    # ------------------------------------------------------ students ----
    def update_student_display_name(self, student_id: str, display_name: str) -> None:
        if not display_name.strip():
            raise ValueError("display_name must not be empty")
        with self._lock:
            cursor = self.connection.execute(
                "UPDATE students SET display_name = ?, updated_at = ? "
                "WHERE student_id = ?",
                (display_name.strip(), utc_now(), student_id),
            )
            if cursor.rowcount == 0:
                raise ValueError("student does not exist: " + student_id)

    def list_students(self) -> List[StudentRecord]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT * FROM students ORDER BY created_at, student_id"
            ).fetchall()
        return [
            StudentRecord(
                student_id=row["student_id"],
                display_name=row["display_name"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                status=row["status"],
                metadata=_load_json(row["metadata_json"]),
                schema_version=row["schema_version"],
            )
            for row in rows
        ]

    def get_event_origin_counts(self, student_id: str) -> Dict[str, int]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT data_origin, COUNT(*) AS count FROM learning_events "
                "WHERE student_id = ? GROUP BY data_origin",
                (student_id,),
            ).fetchall()
        return {row["data_origin"]: int(row["count"]) for row in rows}

    def next_day_index(self, student_id: str) -> int:
        with self._lock:
            row = self.connection.execute(
                "SELECT MAX(day_index) AS max_day FROM learning_events "
                "WHERE student_id = ?",
                (student_id,),
            ).fetchone()
        if row is None or row["max_day"] is None:
            return 0
        return int(row["max_day"]) + 1

    # ---------------------------------------------------- assessments ----
    def record_assessment(
        self,
        assessment: AssessmentRecord,
        update_knowledge: bool = True,
    ) -> AssessmentRecord:
        self._require_student(assessment.student_id)
        with self.atomic():
            if assessment.knowledge_id:
                row = self.connection.execute(
                    "SELECT knowledge_id FROM knowledge_points WHERE knowledge_id = ?",
                    (assessment.knowledge_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(
                        "knowledge point does not exist: " + assessment.knowledge_id
                    )
            if assessment.event_id:
                row = self.connection.execute(
                    "SELECT student_id FROM learning_events WHERE event_id = ?",
                    (assessment.event_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("assessment event does not exist")
                if row["student_id"] != assessment.student_id:
                    raise ValueError("assessment event belongs to another student")
            try:
                self.connection.execute(
                    "INSERT INTO assessments("
                    "assessment_id, student_id, knowledge_id, event_id, timestamp, "
                    "score, max_score, outcome, evidence_json, data_origin, "
                    "model_version, schema_version, correctness, understanding, "
                    "application, transfer, difficulty, hints_used, attempts"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        assessment.assessment_id,
                        assessment.student_id,
                        assessment.knowledge_id,
                        assessment.event_id,
                        assessment.timestamp,
                        assessment.score,
                        assessment.max_score,
                        assessment.outcome,
                        _json(assessment.evidence),
                        assessment.data_origin,
                        assessment.model_version,
                        assessment.schema_version,
                        1 if assessment.correctness is True
                        else 0 if assessment.correctness is False else None,
                        assessment.understanding,
                        assessment.application,
                        assessment.transfer,
                        assessment.difficulty,
                        assessment.hints_used,
                        assessment.attempts,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("assessment could not be written: " + str(exc)) from exc
            if update_knowledge and assessment.knowledge_id:
                self._apply_assessment_to_knowledge(assessment)
        return assessment

    def _apply_assessment_to_knowledge(self, assessment: AssessmentRecord) -> None:
        normalized = assessment.normalized_score()
        if normalized is None:
            return
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM knowledge_states WHERE student_id = ? AND knowledge_id = ?",
                (assessment.student_id, assessment.knowledge_id),
            ).fetchone()
        prior_mastery = float(row["mastery"]) if row else 0.0
        attempts = int(row["attempts"]) if row else 0
        correct_count = int(row["correct_count"]) if row else 0
        error_count = int(row["error_count"]) if row else 0
        streak = int(row["streak"]) if row else 0
        forgetting_rate = float(row["forgetting_rate"]) if row else 0.02
        prior_understanding = float(row["understanding"]) if row else 0.0
        prior_application = float(row["application"]) if row else 0.0
        prior_transfer = float(row["transfer"]) if row else 0.0
        prior_forgetting_level = float(row["forgetting_level"]) if row else 0.0
        last_practiced_at = row["last_practiced_at"] if row else None

        if last_practiced_at:
            elapsed_days = max(
                0.0,
                (
                    parse_utc(assessment.timestamp) - parse_utc(last_practiced_at)
                ).total_seconds()
                / 86400.0,
            )
        else:
            elapsed_days = 0.0
        decay = min(0.50, max(0.0, forgetting_rate * elapsed_days))
        prior_mastery = max(0.0, prior_mastery * (1.0 - decay))

        alpha = max(0.20, 0.50 - 0.05 * min(attempts, 6))
        mastery = max(0.0, min(1.0, prior_mastery * (1.0 - alpha) + normalized * alpha))
        attempts += 1
        if assessment.outcome == "correct":
            correct_count += 1
            streak += 1
        elif assessment.outcome == "incorrect":
            error_count += 1
            streak = 0
        elif assessment.outcome in ("partial", "retry_correct"):
            streak = max(1, streak)
        origin_factor = {
            "real": 1.0,
            "self_reported": 0.85,
            "simulated": 0.80,
            "inferred": 0.65,
        }[assessment.data_origin]
        confidence = (
            0.35 + 0.55 * (attempts / float(attempts + 4))
        ) * origin_factor
        confidence = max(0.0, min(1.0, confidence))
        evidence = assessment.evidence if isinstance(assessment.evidence, dict) else {}

        def _blend(field: str, fallback: float, old: float) -> float:
            raw = evidence.get(field)
            if raw is None:
                raw = fallback
            try:
                target = max(0.0, min(1.0, float(raw)))
            except (TypeError, ValueError):
                target = fallback
            return max(0.0, min(1.0, old * (1.0 - alpha) + target * alpha))

        understanding = _blend("understanding", normalized, prior_understanding)
        application = _blend("application", normalized, prior_application)
        transfer_fallback = 0.8 if normalized >= 0.8 else 0.4 if normalized >= 0.5 else 0.0
        transfer = _blend("transfer", transfer_fallback, prior_transfer)
        forgetting_level = max(
            forgetting_rate * (1.0 - normalized),
            min(
                1.0,
                (prior_forgetting_level + decay) * (1.0 - 0.55 * normalized),
            ),
        )
        scheduled = next_review_at(assessment.timestamp, mastery, streak)
        self.connection.execute(
            "INSERT INTO knowledge_states("
            "student_id, knowledge_id, mastery, confidence, attempts, "
            "correct_count, error_count, streak, last_practiced_at, "
            "forgetting_rate, next_review_at, understanding, application, "
            "transfer, forgetting_level, data_origin, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(student_id, knowledge_id) DO UPDATE SET "
            "mastery = excluded.mastery, confidence = excluded.confidence, "
            "attempts = excluded.attempts, correct_count = excluded.correct_count, "
            "error_count = excluded.error_count, streak = excluded.streak, "
            "last_practiced_at = excluded.last_practiced_at, "
            "forgetting_rate = excluded.forgetting_rate, "
            "next_review_at = excluded.next_review_at, "
            "understanding = excluded.understanding, "
            "application = excluded.application, "
            "transfer = excluded.transfer, "
            "forgetting_level = excluded.forgetting_level, "
            "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
            (
                assessment.student_id,
                assessment.knowledge_id,
                mastery,
                confidence,
                attempts,
                correct_count,
                error_count,
                streak,
                assessment.timestamp,
                forgetting_rate,
                scheduled,
                understanding,
                application,
                transfer,
                forgetting_level,
                assessment.data_origin,
                assessment.timestamp,
            ),
        )

    def seed_knowledge_state(
        self,
        student_id: str,
        knowledge_id: str,
        mastery: float,
        confidence: float = 0.5,
        attempts: int = 0,
        correct_count: int = 0,
        error_count: int = 0,
        streak: int = 0,
        last_practiced_at: Optional[str] = None,
        forgetting_rate: float = 0.02,
        data_origin: str = "simulated",
        timestamp: Optional[str] = None,
        understanding: float = 0.0,
        application: float = 0.0,
        transfer: float = 0.0,
        forgetting_level: float = 0.0,
    ) -> None:
        """Seed the derived projection from an imported skill snapshot."""

        self._require_student(student_id)
        self._require_knowledge_point(knowledge_id)
        last_seen = (
            normalize_timestamp(last_practiced_at) if last_practiced_at else None
        )
        scheduled = (
            next_review_at(last_seen, float(mastery), int(streak))
            if last_seen
            else None
        )
        now = normalize_timestamp(timestamp or utc_now())
        origin = normalize_data_origin(data_origin)
        with self._lock:
            self.connection.execute(
                "INSERT INTO knowledge_states("
                "student_id, knowledge_id, mastery, confidence, attempts, "
                "correct_count, error_count, streak, last_practiced_at, "
                "forgetting_rate, next_review_at, understanding, application, "
                "transfer, forgetting_level, data_origin, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(student_id, knowledge_id) DO UPDATE SET "
                "mastery = excluded.mastery, confidence = excluded.confidence, "
                "attempts = excluded.attempts, correct_count = excluded.correct_count, "
                "error_count = excluded.error_count, streak = excluded.streak, "
                "last_practiced_at = excluded.last_practiced_at, "
                "forgetting_rate = excluded.forgetting_rate, "
                "next_review_at = excluded.next_review_at, "
                "understanding = excluded.understanding, "
                "application = excluded.application, "
                "transfer = excluded.transfer, "
                "forgetting_level = excluded.forgetting_level, "
                "data_origin = excluded.data_origin, updated_at = excluded.updated_at",
                (
                    student_id,
                    knowledge_id,
                    max(0.0, min(1.0, float(mastery))),
                    max(0.0, min(1.0, float(confidence))),
                    max(0, int(attempts)),
                    max(0, int(correct_count)),
                    max(0, int(error_count)),
                    max(0, int(streak)),
                    last_seen,
                    max(0.0, min(1.0, float(forgetting_rate))),
                    scheduled,
                    max(0.0, min(1.0, float(understanding))),
                    max(0.0, min(1.0, float(application))),
                    max(0.0, min(1.0, float(transfer))),
                    max(0.0, min(1.0, float(forgetting_level))),
                    origin,
                    now,
                ),
            )

    def _require_knowledge_point(self, knowledge_id: str) -> None:
        with self._lock:
            row = self.connection.execute(
                "SELECT knowledge_id FROM knowledge_points WHERE knowledge_id = ?",
                (knowledge_id,),
            ).fetchone()
        if row is None:
            raise ValueError("knowledge point does not exist: " + knowledge_id)

    def query_assessments(
        self,
        student_id: str,
        knowledge_id: Optional[str] = None,
        limit: Optional[int] = None,
        newest_first: bool = False,
    ) -> List[AssessmentRecord]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if knowledge_id is not None:
            clauses.append("knowledge_id = ?")
            params.append(knowledge_id)
        order = "DESC" if newest_first else "ASC"
        sql = (
            "SELECT * FROM assessments WHERE "
            + " AND ".join(clauses)
            + " ORDER BY timestamp " + order + ", assessment_id " + order
        )
        if limit is not None:
            if int(limit) < 1:
                raise ValueError("limit must be at least 1")
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            AssessmentRecord(
                assessment_id=row["assessment_id"],
                student_id=row["student_id"],
                knowledge_id=row["knowledge_id"],
                event_id=row["event_id"],
                timestamp=row["timestamp"],
                score=row["score"],
                max_score=row["max_score"],
                outcome=row["outcome"],
                evidence=_load_json(row["evidence_json"]),
                data_origin=row["data_origin"],
                model_version=row["model_version"],
                schema_version=row["schema_version"],
                correctness=(
                    bool(row["correctness"])
                    if "correctness" in row.keys() and row["correctness"] is not None
                    else None
                ),
                understanding=(
                    row["understanding"]
                    if "understanding" in row.keys() and row["understanding"] is not None
                    else None
                ),
                application=(
                    row["application"]
                    if "application" in row.keys() and row["application"] is not None
                    else None
                ),
                transfer=(
                    row["transfer"]
                    if "transfer" in row.keys() and row["transfer"] is not None
                    else None
                ),
                difficulty=(
                    row["difficulty"]
                    if "difficulty" in row.keys() and row["difficulty"] is not None
                    else None
                ),
                hints_used=(
                    row["hints_used"] if "hints_used" in row.keys() else 0
                ),
                attempts=row["attempts"] if "attempts" in row.keys() else 1,
            )
            for row in rows
        ]

    def get_knowledge_states(
        self,
        student_id: str,
        subject: Optional[str] = None,
    ) -> List[KnowledgeStateRecord]:
        clauses = ["ks.student_id = ?"]
        params: List[Any] = [student_id]
        if subject:
            clauses.append("kp.subject = ?")
            params.append(subject)
        sql = (
            "SELECT ks.*, kp.subject, kp.name, kp.chapter "
            "FROM knowledge_states AS ks "
            "JOIN knowledge_points AS kp ON kp.knowledge_id = ks.knowledge_id "
            "WHERE " + " AND ".join(clauses) +
            " ORDER BY ks.mastery ASC, kp.subject ASC, kp.name ASC"
        )
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            KnowledgeStateRecord(
                student_id=row["student_id"],
                knowledge_id=row["knowledge_id"],
                subject=row["subject"],
                name=row["name"],
                chapter=row["chapter"],
                mastery=float(row["mastery"]),
                confidence=float(row["confidence"]),
                attempts=int(row["attempts"]),
                correct_count=int(row["correct_count"]),
                error_count=int(row["error_count"]),
                streak=int(row["streak"]),
                last_practiced_at=row["last_practiced_at"],
                forgetting_rate=float(row["forgetting_rate"]),
                next_review_at=row["next_review_at"],
                data_origin=row["data_origin"],
                updated_at=row["updated_at"],
                understanding=(
                    row["understanding"] if "understanding" in row.keys() else 0.0
                ),
                application=row["application"] if "application" in row.keys() else 0.0,
                transfer=row["transfer"] if "transfer" in row.keys() else 0.0,
                forgetting_level=(
                    row["forgetting_level"] if "forgetting_level" in row.keys() else 0.0
                ),
            )
            for row in rows
        ]

    def list_knowledge_points(
        self,
        subject: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if subject:
            clauses.append("subject = ?")
            params.append(subject)
        sql = "SELECT * FROM knowledge_points"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY subject, knowledge_id"
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "knowledge_id": row["knowledge_id"],
                "subject": row["subject"],
                "chapter": row["chapter"],
                "name": row["name"],
                "description": row["description"],
                "difficulty": float(row["difficulty"]),
                "prerequisites": _load_json(row["prerequisites_json"]),
                "metadata": _load_json(row["metadata_json"]),
                "data_origin": row["data_origin"],
            }
            for row in rows
        ]

    # ------------------------------------------------- analyses/reports ----
    def record_analysis_report(
        self,
        student_id: str,
        kind: str,
        title: str,
        summary: str,
        structured: Dict[str, Any],
        markdown: str,
        evidence_hash: str,
        data_origin: str = "inferred",
        model_version: Optional[str] = None,
        timestamp: Optional[str] = None,
    ) -> str:
        self._require_student(student_id)
        ensure_json_object(structured, "structured")
        if not kind.strip() or not title.strip() or not summary.strip():
            raise ValueError("kind, title and summary are required")
        if not evidence_hash.strip():
            raise ValueError("evidence_hash must not be empty")
        report_id = uuid4().hex
        with self._lock:
            self.connection.execute(
                "INSERT INTO analysis_reports("
                "report_id, student_id, kind, model_version, data_origin, "
                "evidence_hash, title, summary, structured_json, markdown, "
                "created_at, schema_version"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report_id,
                    student_id,
                    kind.strip(),
                    model_version,
                    normalize_data_origin(data_origin),
                    evidence_hash.strip(),
                    title.strip(),
                    summary.strip(),
                    _json(structured),
                    markdown,
                    normalize_timestamp(timestamp or utc_now()),
                    SCHEMA_VERSION,
                ),
            )
        return report_id

    def list_analysis_reports(
        self,
        student_id: str,
        kind: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["student_id = ?"]
        params: List[Any] = [student_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        sql = (
            "SELECT * FROM analysis_reports WHERE " + " AND ".join(clauses) +
            " ORDER BY created_at DESC, report_id DESC"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "report_id": row["report_id"],
                "student_id": row["student_id"],
                "kind": row["kind"],
                "model_version": row["model_version"],
                "data_origin": row["data_origin"],
                "evidence_hash": row["evidence_hash"],
                "title": row["title"],
                "summary": row["summary"],
                "structured": _load_json(row["structured_json"]),
                "markdown": row["markdown"],
                "created_at": row["created_at"],
                "schema_version": row["schema_version"],
            }
            for row in rows
        ]

    # -------------------------------------------------- import ledger ----
    def find_import(
        self,
        student_id: str,
        source_kind: str,
        source_sha256: str,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM import_ledger WHERE student_id = ? "
                "AND source_kind = ? AND source_sha256 = ?",
                (student_id, source_kind, source_sha256),
            ).fetchone()
        if row is None:
            return None
        return {
            "import_id": row["import_id"],
            "student_id": row["student_id"],
            "source_kind": row["source_kind"],
            "source_path": row["source_path"],
            "source_sha256": row["source_sha256"],
            "report": _load_json(row["report_json"]),
            "imported_at": row["imported_at"],
        }

    def record_import(
        self,
        student_id: str,
        source_kind: str,
        source_path: str,
        source_sha256: str,
        report: Dict[str, Any],
        timestamp: Optional[str] = None,
    ) -> str:
        self._require_student(student_id)
        if not source_kind.strip() or not source_sha256.strip():
            raise ValueError("source_kind and source_sha256 are required")
        with self.atomic():
            existing = self.find_import(student_id, source_kind, source_sha256)
            if existing is not None:
                return existing["import_id"]
            import_id = uuid4().hex
            self.connection.execute(
                "INSERT INTO import_ledger("
                "import_id, student_id, source_kind, source_path, source_sha256, "
                "report_json, imported_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    import_id,
                    student_id,
                    source_kind.strip(),
                    str(source_path),
                    source_sha256.strip(),
                    _json(report),
                    normalize_timestamp(timestamp or utc_now()),
                ),
            )
        return import_id

    def list_imports(
        self,
        student_id: str,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        sql = (
            "SELECT * FROM import_ledger WHERE student_id = ? "
            "ORDER BY imported_at DESC, import_id DESC"
        )
        params: List[Any] = [student_id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self.connection.execute(sql, params).fetchall()
        return [
            {
                "import_id": row["import_id"],
                "student_id": row["student_id"],
                "source_kind": row["source_kind"],
                "source_path": row["source_path"],
                "source_sha256": row["source_sha256"],
                "report": _load_json(row["report_json"]),
                "imported_at": row["imported_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------ settings ----
    def set_setting(self, key: str, value: Any, timestamp: Optional[str] = None) -> None:
        if not key.strip():
            raise ValueError("setting key must not be empty")
        with self._lock:
            self.connection.execute(
                "INSERT INTO app_settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key.strip(), _json(value), normalize_timestamp(timestamp or utc_now())),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self.connection.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return _load_json(row["value"])
        except ValueError:
            return default

    def summary(self) -> Dict[str, Any]:
        result = {"database": str(self.db_path)}
        with self._lock:
            for table in ALL_TABLES:
                count = self.connection.execute(
                    "SELECT COUNT(*) FROM " + table
                ).fetchone()[0]
                result[table] = int(count)
        result["schema"] = self.validate_schema()
        return result
