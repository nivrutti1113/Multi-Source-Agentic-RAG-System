"""LangSmith tracing configuration, remote stats query, and local SQLite telemetry."""

from __future__ import annotations

import json
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langsmith import Client

from src.config import Settings


@dataclass(slots=True)
class LatencySummary:
    """Summary of agent run latencies and tool usage."""

    total_runs: int
    p50_seconds: float
    p95_seconds: float
    mean_seconds: float
    success_rate: float
    source: str
    tool_counts: dict[str, int]


def configure_langsmith(settings: Settings) -> dict[str, Any]:
    """Configure LangSmith tracing environment variables and return status info."""
    enabled = settings.configure_langsmith_env()
    return {
        "enabled": enabled,
        "project": settings.langchain_project,
        "endpoint": settings.langchain_endpoint,
        "has_api_key": bool(settings.langchain_api_key),
    }


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    idx = (len(sorted_values) - 1) * pct
    low = int(idx)
    high = min(low + 1, len(sorted_values) - 1)
    frac = idx - low
    return sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac


def fetch_langsmith_stats(settings: Settings, limit: int = 100) -> LatencySummary | None:
    """Query recent root runs from LangSmith to compute live P50/P95 latency."""
    if not settings.langchain_api_key:
        return None
    try:
        client = Client(
            api_key=settings.langchain_api_key,
            api_url=settings.langchain_endpoint,
        )
        runs = list(
            client.list_runs(
                project_name=settings.langchain_project,
                is_root=True,
                limit=limit,
            )
        )
        latencies: list[float] = []
        successes = 0
        for run in runs:
            if run.start_time and run.end_time:
                delta = (run.end_time - run.start_time).total_seconds()
                if delta >= 0:
                    latencies.append(delta)
            if run.error is None:
                successes += 1

        if not runs:
            return LatencySummary(
                total_runs=0,
                p50_seconds=0.0,
                p95_seconds=0.0,
                mean_seconds=0.0,
                success_rate=1.0,
                source="langsmith",
                tool_counts={},
            )

        sorted_lat = sorted(latencies)
        return LatencySummary(
            total_runs=len(runs),
            p50_seconds=round(_percentile(sorted_lat, 0.50), 3),
            p95_seconds=round(_percentile(sorted_lat, 0.95), 3),
            mean_seconds=round(statistics.mean(sorted_lat), 3) if sorted_lat else 0.0,
            success_rate=round(successes / len(runs), 3),
            source="langsmith",
            tool_counts={},
        )
    except Exception:
        return None


class TelemetryTracker:
    """Local SQLite telemetry log for agent latency, tool selection, and retrieval mode."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS run_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    retrieval_mode TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    latency_seconds REAL NOT NULL,
                    tools_used TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    trace_url TEXT DEFAULT ''
                )
                """
            )
            conn.commit()

    def record_run(
        self,
        thread_id: str,
        retrieval_mode: str,
        model_name: str,
        latency_seconds: float,
        tools_used: list[str],
        success: bool = True,
        trace_url: str = "",
    ) -> None:
        """Persist a single agent execution metric row."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO run_telemetry
                (timestamp, thread_id, retrieval_mode, model_name, latency_seconds, tools_used, success, trace_url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    thread_id,
                    retrieval_mode,
                    model_name,
                    round(latency_seconds, 4),
                    json.dumps(tools_used),
                    1 if success else 0,
                    trace_url,
                ),
            )
            conn.commit()

    def get_summary(self) -> LatencySummary:
        """Aggregate P50/P95/mean latency and tool counts from local telemetry."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT latency_seconds, tools_used, success FROM run_telemetry ORDER BY id DESC LIMIT 500"
            ).fetchall()

        if not rows:
            return LatencySummary(
                total_runs=0,
                p50_seconds=0.0,
                p95_seconds=0.0,
                mean_seconds=0.0,
                success_rate=1.0,
                source="local_sqlite",
                tool_counts={},
            )

        latencies = sorted(float(r["latency_seconds"]) for r in rows)
        successes = sum(int(r["success"]) for r in rows)
        tool_counts: dict[str, int] = {}
        for r in rows:
            for tool in json.loads(r["tools_used"]):
                tool_counts[tool] = tool_counts.get(tool, 0) + 1

        return LatencySummary(
            total_runs=len(rows),
            p50_seconds=round(_percentile(latencies, 0.50), 3),
            p95_seconds=round(_percentile(latencies, 0.95), 3),
            mean_seconds=round(statistics.mean(latencies), 3),
            success_rate=round(successes / len(rows), 3),
            source="local_sqlite",
            tool_counts=dict(sorted(tool_counts.items(), key=lambda x: x[1], reverse=True)),
        )

    def get_recent_runs(self, limit: int = 30) -> list[dict[str, Any]]:
        """Return recent run telemetry rows for inspection."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT timestamp, thread_id, retrieval_mode, model_name, latency_seconds, tools_used, success, trace_url "
                "FROM run_telemetry ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        results = []
        for r in rows:
            item = dict(r)
            item["tools_used"] = json.loads(item["tools_used"])
            item["success"] = bool(item["success"])
            results.append(item)
        return results
