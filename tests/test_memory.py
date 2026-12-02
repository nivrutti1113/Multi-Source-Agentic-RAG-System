"""Tests for SQLite thread persistence and telemetry tracking."""

from pathlib import Path

from src.memory.session_store import SessionStore
from src.observability.langsmith_utils import TelemetryTracker


def test_session_store_lifecycle(tmp_path: Path):
    db_path = tmp_path / "conversations.db"
    store = SessionStore(db_path=db_path)

    tid = store.create_thread("New Conversation", thread_id="t-1")
    assert tid == "t-1"

    store.touch_thread("t-1", user_query="What is the FY2025 revenue of Aurora Cloud Corp?", increment_messages=2)
    meta = store.get_thread("t-1")
    assert meta is not None
    assert meta.message_count == 2
    assert "FY2025 revenue" in meta.title

    store.rename_thread("t-1", "Aurora Q4 Analysis")
    assert store.get_thread("t-1").title == "Aurora Q4 Analysis"

    threads = store.list_threads()
    assert len(threads) == 1

    store.delete_thread("t-1")
    assert store.get_thread("t-1") is None


def test_telemetry_p50_p95_aggregation(tmp_path: Path):
    tracker = TelemetryTracker(db_path=tmp_path / "telemetry.db")
    latencies = [0.8, 1.0, 1.1, 1.2, 2.0]
    for i, lat in enumerate(latencies):
        tracker.record_run(
            thread_id=f"t-{i}",
            retrieval_mode="hybrid_rerank",
            model_name="openai/gpt-oss-120b",
            latency_seconds=lat,
            tools_used=["document_search", "calculator"] if i % 2 == 0 else ["document_search"],
            success=True,
        )

    summary = tracker.get_summary()
    assert summary.total_runs == 5
    assert summary.p50_seconds == 1.1
    assert summary.p95_seconds >= 1.8
    assert summary.tool_counts["document_search"] == 5
    assert summary.tool_counts["calculator"] == 3
