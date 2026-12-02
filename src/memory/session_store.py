"""SQLite-backed persistent thread metadata and LangGraph SqliteSaver integration."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from langgraph.checkpoint.sqlite import SqliteSaver


@dataclass(slots=True)
class ThreadMetadata:
    """Metadata describing a persisted conversation thread."""

    thread_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def create_sqlite_checkpointer(db_path: Path | str) -> Iterator[SqliteSaver]:
    """Open a LangGraph SqliteSaver context manager with WAL mode enabled."""
    resolved = str(db_path)
    if resolved != ":memory:":
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(resolved) as saver:
        yield saver


class SessionStore:
    """Manages conversation thread metadata alongside LangGraph SQLite checkpoints."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_threads (
                    thread_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()

    def create_thread(self, title: str = "New Conversation", thread_id: str | None = None) -> str:
        """Create and persist a new thread entry, returning its thread_id."""
        tid = thread_id or f"thread-{uuid.uuid4().hex[:8]}"
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO conversation_threads
                (thread_id, title, created_at, updated_at, message_count)
                VALUES (?, ?, ?, ?, 0)
                """,
                (tid, title.strip() or "New Conversation", now, now),
            )
            conn.commit()
        return tid

    def ensure_thread(self, thread_id: str, default_title: str = "New Conversation") -> ThreadMetadata:
        """Ensure a thread exists and return its metadata."""
        existing = self.get_thread(thread_id)
        if existing is not None:
            return existing
        self.create_thread(title=default_title, thread_id=thread_id)
        meta = self.get_thread(thread_id)
        assert meta is not None
        return meta

    def get_thread(self, thread_id: str) -> ThreadMetadata | None:
        """Fetch metadata for a single thread."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT thread_id, title, created_at, updated_at, message_count "
                "FROM conversation_threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        if row is None:
            return None
        return ThreadMetadata(**dict(row))

    def list_threads(self, limit: int = 50) -> list[ThreadMetadata]:
        """List threads ordered by most recently updated."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT thread_id, title, created_at, updated_at, message_count "
                "FROM conversation_threads ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [ThreadMetadata(**dict(r)) for r in rows]

    def touch_thread(
        self,
        thread_id: str,
        user_query: str | None = None,
        increment_messages: int = 2,
    ) -> None:
        """Update thread timestamp, message count, and auto-title on first prompt."""
        meta = self.ensure_thread(thread_id)
        now = _utc_now_iso()
        new_title = meta.title
        if user_query and meta.title == "New Conversation":
            snippet = " ".join(user_query.strip().split())
            new_title = (snippet[:48] + "...") if len(snippet) > 48 else snippet

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE conversation_threads
                SET title = ?, updated_at = ?, message_count = message_count + ?
                WHERE thread_id = ?
                """,
                (new_title, now, increment_messages, thread_id),
            )
            conn.commit()

    def rename_thread(self, thread_id: str, title: str) -> None:
        """Rename an existing conversation thread."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE conversation_threads SET title = ?, updated_at = ? WHERE thread_id = ?",
                (title.strip() or "Untitled Conversation", _utc_now_iso(), thread_id),
            )
            conn.commit()

    def delete_thread(self, thread_id: str) -> None:
        """Delete thread metadata and any LangGraph checkpoints for that thread."""
        with self._connect() as conn:
            conn.execute("DELETE FROM conversation_threads WHERE thread_id = ?", (thread_id,))
            # Clean LangGraph SqliteSaver tables if they have been created in this DB
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for table_name in ("checkpoints", "writes"):
                if table_name in tables:
                    conn.execute(
                        f"DELETE FROM {table_name} WHERE thread_id = ?", (thread_id,)
                    )
            conn.commit()
