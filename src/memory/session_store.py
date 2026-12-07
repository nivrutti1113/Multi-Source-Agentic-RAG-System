"""SQLite + PostgreSQL persistent thread metadata and LangGraph checkpointer integration."""

from __future__ import annotations

import random
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    PendingWrite,
)
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlalchemy import delete, select

from src.db.models import (
    LangGraphCheckpointRecord,
    LangGraphWriteRecord,
    get_session_factory,
)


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


class SQLAlchemyCheckpointSaver(BaseCheckpointSaver[str]):
    """Unified SQLAlchemy-backed LangGraph checkpointer supporting PostgreSQL and SQLite."""

    def __init__(self, database_url: str) -> None:
        super().__init__()
        self.database_url = database_url
        self._factory = get_session_factory(database_url)

    def get_next_version(self, current: str | None, channel: Any) -> str:
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(str(current).split(".")[0])
        return f"{current_v + 1:032}.{random.random():016}"

    def _to_tuple(
        self,
        sess: Any,
        rec: LangGraphCheckpointRecord,
    ) -> CheckpointTuple:
        writes_rows = sess.scalars(
            select(LangGraphWriteRecord)
            .where(
                LangGraphWriteRecord.thread_id == rec.thread_id,
                LangGraphWriteRecord.checkpoint_ns == rec.checkpoint_ns,
                LangGraphWriteRecord.checkpoint_id == rec.checkpoint_id,
            )
            .order_by(LangGraphWriteRecord.idx.asc())
        ).all()
        pending_writes: list[PendingWrite] = [
            (
                w.task_id,
                w.channel,
                self.serde.loads_typed((w.value_type, w.value_blob)),
            )
            for w in writes_rows
        ]
        resolved_cfg: RunnableConfig = {
            "configurable": {
                "thread_id": rec.thread_id,
                "checkpoint_ns": rec.checkpoint_ns,
                "checkpoint_id": rec.checkpoint_id,
            }
        }
        parent_cfg: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": rec.thread_id,
                    "checkpoint_ns": rec.checkpoint_ns,
                    "checkpoint_id": rec.parent_checkpoint_id,
                }
            }
            if rec.parent_checkpoint_id
            else None
        )
        checkpoint = self.serde.loads_typed((rec.checkpoint_type, rec.checkpoint_blob))
        metadata = self.serde.loads_typed((rec.metadata_type, rec.metadata_blob))
        return CheckpointTuple(
            config=resolved_cfg,
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_cfg,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        cfg = config.get("configurable", {})
        thread_id = str(cfg.get("thread_id", ""))
        checkpoint_ns = str(cfg.get("checkpoint_ns", ""))
        checkpoint_id = cfg.get("checkpoint_id")

        with self._factory() as sess:
            stmt = select(LangGraphCheckpointRecord).where(
                LangGraphCheckpointRecord.thread_id == thread_id,
                LangGraphCheckpointRecord.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(
                    LangGraphCheckpointRecord.checkpoint_id == str(checkpoint_id)
                )
            else:
                stmt = stmt.order_by(LangGraphCheckpointRecord.checkpoint_id.desc())
            rec = sess.scalars(stmt.limit(1)).first()
            if rec is None:
                return None
            return self._to_tuple(sess, rec)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        with self._factory() as sess:
            stmt = select(LangGraphCheckpointRecord)
            if config:
                cfg = config.get("configurable", {})
                if "thread_id" in cfg:
                    stmt = stmt.where(
                        LangGraphCheckpointRecord.thread_id == str(cfg["thread_id"])
                    )
                if "checkpoint_ns" in cfg:
                    stmt = stmt.where(
                        LangGraphCheckpointRecord.checkpoint_ns
                        == str(cfg["checkpoint_ns"])
                    )
            if before:
                before_id = before.get("configurable", {}).get("checkpoint_id")
                if before_id:
                    stmt = stmt.where(
                        LangGraphCheckpointRecord.checkpoint_id < str(before_id)
                    )
            stmt = stmt.order_by(LangGraphCheckpointRecord.checkpoint_id.desc())
            rows = sess.scalars(stmt).all()

            emitted = 0
            for rec in rows:
                tup = self._to_tuple(sess, rec)
                if filter:
                    meta = tup.metadata or {}
                    if not all(meta.get(k) == v for k, v in filter.items()):
                        continue
                yield tup
                emitted += 1
                if limit is not None and emitted >= limit:
                    break

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        cfg = config.get("configurable", {})
        thread_id = str(cfg.get("thread_id", ""))
        checkpoint_ns = str(cfg.get("checkpoint_ns", ""))
        parent_id = cfg.get("checkpoint_id")

        ckpt_type, ckpt_blob = self.serde.dumps_typed(checkpoint)
        meta_type, meta_blob = self.serde.dumps_typed(metadata)
        ckpt_id = str(checkpoint["id"])

        with self._factory() as sess:
            sess.merge(
                LangGraphCheckpointRecord(
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=ckpt_id,
                    parent_checkpoint_id=str(parent_id) if parent_id else None,
                    checkpoint_type=ckpt_type,
                    checkpoint_blob=ckpt_blob,
                    metadata_type=meta_type,
                    metadata_blob=meta_blob,
                )
            )
            sess.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": ckpt_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        cfg = config.get("configurable", {})
        thread_id = str(cfg.get("thread_id", ""))
        checkpoint_ns = str(cfg.get("checkpoint_ns", ""))
        checkpoint_id = str(cfg.get("checkpoint_id", ""))

        with self._factory() as sess:
            for idx, (channel, value) in enumerate(writes):
                val_type, val_blob = self.serde.dumps_typed(value)
                sess.merge(
                    LangGraphWriteRecord(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        task_id=str(task_id),
                        idx=idx,
                        channel=str(channel),
                        value_type=val_type,
                        value_blob=val_blob,
                        task_path=str(task_path or ""),
                    )
                )
            sess.commit()

    def delete_thread(self, thread_id: str) -> None:
        with self._factory() as sess:
            sess.execute(
                delete(LangGraphWriteRecord).where(
                    LangGraphWriteRecord.thread_id == thread_id
                )
            )
            sess.execute(
                delete(LangGraphCheckpointRecord).where(
                    LangGraphCheckpointRecord.thread_id == thread_id
                )
            )
            sess.commit()


@contextmanager
def create_sqlite_checkpointer(
    db_path: Path | str,
    database_url: str = "",
) -> Iterator[BaseCheckpointSaver[Any]]:
    """Open a PostgreSQL/SQLAlchemy checkpointer when DATABASE_URL is configured, else SqliteSaver."""
    normalized = (database_url or "").strip()
    if normalized and not normalized.startswith("sqlite"):
        if normalized.startswith("postgres://"):
            normalized = "postgresql://" + normalized[len("postgres://") :]
        if normalized.startswith("postgresql://"):
            import importlib.util

            if importlib.util.find_spec("psycopg") is not None:
                normalized = "postgresql+psycopg://" + normalized[len("postgresql://") :]
        yield SQLAlchemyCheckpointSaver(normalized)
        return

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
