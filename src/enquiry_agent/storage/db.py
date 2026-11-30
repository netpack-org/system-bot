"""SQLite storage for sessions, state transitions, Q&A audit logs, and duplicate detection."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from pydantic import BaseModel

from enquiry_agent.models.schema import DraftEnquiry
from enquiry_agent.models.state import SessionState, validate_transition


class SessionRecord(BaseModel):
    """Persistent representation of an enquiry automation session."""

    id: str
    state: SessionState
    dry_run: bool
    draft: DraftEnquiry
    questions_json: list[dict[str, Any]]
    answers_json: list[dict[str, Any]]
    screenshots: list[str]
    readback: dict[str, Any]
    source_files: list[str]
    error_message: str | None = None
    duplicate_warning: str | None = None
    created_at: str
    updated_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def compute_enquiry_fingerprint(draft: DraftEnquiry) -> str:
    """Compute a deterministic hash for 24h duplicate detection (sender, receiver, items)."""
    items_norm = sorted(
        [
            {
                "desc": (item.description or "").strip().lower(),
                "qty": item.quantity,
                "unit_value": str(item.unit_value or ""),
            }
            for item in draft.items
        ],
        key=lambda x: (x["desc"], x["qty"] or 0),
    )
    payload = {
        "sender_customer": (draft.sender.customer_name or "").strip().lower(),
        "receiver_name": (draft.receiver.name or "").strip().lower(),
        "receiver_phone": (draft.receiver.telephone or "").strip(),
        "items": items_norm,
    }
    raw = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuditDatabase:
    """Thread-safe SQLite store for sessions and full audit trails."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    draft_json TEXT NOT NULL,
                    questions_json TEXT NOT NULL DEFAULT '[]',
                    answers_json TEXT NOT NULL DEFAULT '[]',
                    screenshots_json TEXT NOT NULL DEFAULT '[]',
                    readback_json TEXT NOT NULL DEFAULT '{}',
                    source_files_json TEXT NOT NULL DEFAULT '[]',
                    error_message TEXT,
                    duplicate_warning TEXT,
                    fingerprint TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS state_transitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    from_state TEXT NOT NULL,
                    to_state TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );
                """
            )

    def create_session(self, dry_run: bool = False) -> SessionRecord:
        session_id = uuid.uuid4().hex[:12]
        now = _utc_now_iso()
        draft = DraftEnquiry()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    id, state, dry_run, draft_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    SessionState.CREATED.value,
                    1 if dry_run else 0,
                    draft.model_dump_json(),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_events (session_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, "session_created", json.dumps({"dry_run": dry_run}), now),
            )
        return self.get_session(session_id)

    def get_session(self, session_id: str) -> SessionRecord:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        if not row:
            raise KeyError(f"Session '{session_id}' not found.")
        return self._row_to_record(row)

    def list_sessions(self, limit: int = 50) -> list[SessionRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def transition(
        self,
        session_id: str,
        to_state: SessionState,
        reason: str = "",
        error_message: str | None = None,
    ) -> SessionRecord:
        current = self.get_session(session_id)
        validate_transition(current.state, to_state)
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET state = ?, error_message = ?, updated_at = ?
                WHERE id = ?
                """,
                (to_state.value, error_message, now, session_id),
            )
            conn.execute(
                """
                INSERT INTO state_transitions (
                    session_id, from_state, to_state, reason, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, current.state.value, to_state.value, reason, now),
            )
        return self.get_session(session_id)

    def update_draft(
        self,
        session_id: str,
        draft: DraftEnquiry,
        duplicate_warning: str | None = None,
    ) -> SessionRecord:
        now = _utc_now_iso()
        fingerprint = compute_enquiry_fingerprint(draft)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET draft_json = ?, fingerprint = ?, duplicate_warning = COALESCE(?, duplicate_warning), updated_at = ?
                WHERE id = ?
                """,
                (draft.model_dump_json(), fingerprint, duplicate_warning, now, session_id),
            )
        return self.get_session(session_id)

    def record_questions(
        self, session_id: str, questions: list[dict[str, Any]]
    ) -> SessionRecord:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET questions_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(questions), now, session_id),
            )
        self.log_event(session_id, "questions_generated", {"count": len(questions)})
        return self.get_session(session_id)

    def record_answers(
        self, session_id: str, answer_entry: dict[str, Any]
    ) -> SessionRecord:
        session = self.get_session(session_id)
        answers = [*session.answers_json, answer_entry]
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET answers_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(answers), now, session_id),
            )
        self.log_event(
            session_id,
            "answers_recorded",
            {"answered_keys": list(answer_entry.get("answers", {}).keys())},
        )
        return self.get_session(session_id)

    def add_source_file(self, session_id: str, file_path: str) -> SessionRecord:
        session = self.get_session(session_id)
        files = [*session.source_files, file_path]
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET source_files_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(files), now, session_id),
            )
        return self.get_session(session_id)

    def update_fill_artifacts(
        self,
        session_id: str,
        screenshots: list[str],
        readback: dict[str, Any],
    ) -> SessionRecord:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET screenshots_json = ?, readback_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(screenshots), json.dumps(readback), now, session_id),
            )
        return self.get_session(session_id)

    def log_event(
        self, session_id: str, event_type: str, payload: dict[str, Any] | None = None
    ) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_events (session_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, event_type, json.dumps(payload or {}), now),
            )

    def get_audit_trail(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        with self._connect() as conn:
            transitions = [
                dict(r)
                for r in conn.execute(
                    "SELECT from_state, to_state, reason, created_at FROM state_transitions WHERE session_id = ? ORDER BY id ASC",
                    (session_id,),
                ).fetchall()
            ]
            events = [
                {
                    "event_type": r["event_type"],
                    "payload": json.loads(r["payload_json"]),
                    "created_at": r["created_at"],
                }
                for r in conn.execute(
                    "SELECT event_type, payload_json, created_at FROM audit_events WHERE session_id = ? ORDER BY id ASC",
                    (session_id,),
                ).fetchall()
            ]
        return {
            "session": session.model_dump(mode="json"),
            "transitions": transitions,
            "events": events,
        }

    def find_recent_duplicate(
        self, session_id: str, draft: DraftEnquiry, hours: int = 24
    ) -> str | None:
        """Return an earlier session ID if a matching enquiry was created within `hours`."""
        fingerprint = compute_enquiry_fingerprint(draft)
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, state, created_at FROM sessions
                WHERE id != ?
                  AND fingerprint = ?
                  AND state IN (?, ?, ?)
                  AND created_at >= ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (
                    session_id,
                    fingerprint,
                    SessionState.SUBMITTED.value,
                    SessionState.AWAITING_APPROVAL.value,
                    SessionState.READY.value,
                    cutoff,
                ),
            ).fetchone()
        if row:
            return row["id"]
        return None

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            id=row["id"],
            state=SessionState(row["state"]),
            dry_run=bool(row["dry_run"]),
            draft=DraftEnquiry.model_validate_json(row["draft_json"]),
            questions_json=json.loads(row["questions_json"]),
            answers_json=json.loads(row["answers_json"]),
            screenshots=json.loads(row["screenshots_json"]),
            readback=json.loads(row["readback_json"]),
            source_files=json.loads(row["source_files_json"]),
            error_message=row["error_message"],
            duplicate_warning=row["duplicate_warning"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
