"""Integration tests for MultiSourceAgenticRAG tool routing and SQLite memory persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from src.agent.graph import MultiSourceAgenticRAG
from src.config import Settings
from src.retrieval.hybrid_retriever import HybridRetriever
from tests.test_retrieval import DeterministicTestEmbeddings, KeywordBoostReranker


class MockToolRoutingLLM(BaseChatModel):
    """Deterministic fake chat model that routes to calculator or document_search."""

    call_log: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "mock-tool-routing-llm"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "MockToolRoutingLLM":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        last_msg = messages[-1]
        if isinstance(last_msg, ToolMessage):
            content = f"Grounded answer based on {last_msg.name}: {last_msg.content}"
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])

        user_text = str(last_msg.content).lower()
        if "calculate" in user_text or "25 * 4" in user_text:
            self.call_log.append("calculator")
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "calculator",
                        "args": {"expression": "25 * 4 + 10"},
                        "id": "call_calc_1",
                        "type": "tool_call",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=msg)])

        if "revenue" in user_text or "aurora" in user_text:
            self.call_log.append("document_search")
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "document_search",
                        "args": {"query": "Aurora revenue", "top_k": 2},
                        "id": "call_doc_1",
                        "type": "tool_call",
                    }
                ],
            )
            return ChatResult(generations=[ChatGeneration(message=msg)])

        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(content=f"Remembered {len(messages)} messages in thread.")
                )
            ]
        )


def test_agent_autonomous_tools_and_sqlite_persistence(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "aurora.md").write_text(
        "Aurora Cloud Corp FY2025 total revenue was $412.8 million.",
        encoding="utf-8",
    )

    settings = Settings(
        GROQ_API_KEY="test-key",
        LANGCHAIN_API_KEY="",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conversations.db",
        TELEMETRY_DB_PATH=tmp_path / "telemetry.db",
    )

    retriever = HybridRetriever(
        settings=settings,
        embeddings=DeterministicTestEmbeddings(),
        reranker=KeywordBoostReranker(),
    )
    retriever.ingest_directory(docs_dir, reset=True)

    agent1 = MultiSourceAgenticRAG(
        settings=settings,
        retriever=retriever,
        llm=MockToolRoutingLLM(),
    )

    # Turn 1: triggers calculator
    res1 = agent1.chat("Please calculate 25 * 4 + 10", thread_id="persist-thread")
    assert "calculator" in res1.tools_used
    assert "110" in res1.answer

    # Turn 2: triggers document_search
    res2 = agent1.chat("What was Aurora revenue?", thread_id="persist-thread", retrieval_mode="hybrid_rerank")
    assert "document_search" in res2.tools_used
    assert "412.8 million" in res2.answer
    assert len(res2.retrieved_chunks) >= 1

    # Turn 3 on a brand new MultiSourceAgenticRAG instance sharing the same SQLite DB
    agent2 = MultiSourceAgenticRAG(
        settings=settings,
        retriever=retriever,
        llm=MockToolRoutingLLM(),
    )
    history = agent2.get_history("persist-thread")
    assert len(history) == 4  # 2 user + 2 assistant turns persisted across instances
    res3 = agent2.chat("Follow up memory check", thread_id="persist-thread")
    assert "Remembered" in res3.answer
    assert agent2.telemetry.get_summary().total_runs == 3
