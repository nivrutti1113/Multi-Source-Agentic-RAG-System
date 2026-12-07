"""LangGraph StateGraph agent with Groq GPT-OSS 120B, 5 autonomous tools, CRAG, SSE streaming, tenant isolation, and SQLite memory."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterator

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from src.agent.prompts import SYSTEM_PROMPT
from src.agent.state import AgentState
from src.config import RetrievalMode, Settings
from src.memory.session_store import SessionStore, create_sqlite_checkpointer
from src.observability.langsmith_utils import TelemetryTracker, configure_langsmith
from src.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk
from src.security.guardrails import inspect_prompt_safety, redact_sensitive_text
from src.tools.calculator import calculator
from src.tools.document_tool import (
    create_document_search_tool,
    register_chunk_capture,
    set_retrieval_context,
    unregister_chunk_capture,
)
from src.tools.stock_tool import stock_price
from src.tools.web_search_tool import web_search
from src.tools.wikipedia_tool import wikipedia_search


@dataclass(slots=True)
class ToolCallDetail:
    """Captured metadata for a single tool invocation during an agent turn."""

    tool_name: str
    args: dict[str, Any]
    output_preview: str


@dataclass(slots=True)
class AgentResponse:
    """Structured response returned after an agent turn."""

    answer: str
    thread_id: str
    retrieval_mode: str
    tools_used: list[str] = field(default_factory=list)
    tool_calls_detail: list[ToolCallDetail] = field(default_factory=list)
    retrieved_chunks: list[RetrievedChunk] = field(default_factory=list)
    latency_seconds: float = 0.0
    model_name: str = ""
    langsmith_enabled: bool = False


class MultiSourceAgenticRAG:
    """End-to-end LangGraph multi-source agentic RAG system with SQLite persistence & streaming."""

    def __init__(
        self,
        settings: Settings,
        retriever: HybridRetriever | None = None,
        llm: BaseChatModel | None = None,
        extra_tools: list[BaseTool] | None = None,
    ) -> None:
        self.settings = settings
        self.langsmith_status = configure_langsmith(settings)
        self.retriever = retriever or HybridRetriever(settings=settings)

        db_path = settings.resolve_path(settings.sqlite_db_path)
        telemetry_path = settings.resolve_path(settings.telemetry_db_path)
        self.sqlite_db_path = db_path
        self.session_store = SessionStore(db_path=db_path)
        self.telemetry = TelemetryTracker(db_path=telemetry_path)

        self.document_tool = create_document_search_tool(
            retriever=self.retriever,
            mode_resolver=lambda: self.settings.retrieval_mode,
        )
        self.tools: list[BaseTool] = [
            self.document_tool,
            web_search,
            wikipedia_search,
            stock_price,
            calculator,
        ]
        if extra_tools:
            self.tools.extend(extra_tools)

        self._custom_llm = llm
        self._bound_llm: Any = None

    def _get_llm(self, model_override: str | None = None) -> BaseChatModel:
        if self._custom_llm is not None:
            return self._custom_llm
        if not self.settings.groq_api_key:
            raise ValueError(
                "GROQ_API_KEY is not set. Add it to your .env file or environment before chatting."
            )
        return ChatGroq(
            model=model_override or self.settings.groq_model,
            temperature=self.settings.groq_temperature,
            api_key=self.settings.groq_api_key,
        )

    def _get_bound_llm(self) -> Any:
        if self._bound_llm is None:
            llm = self._get_llm()
            self._bound_llm = llm.bind_tools(self.tools)
        return self._bound_llm

    def _get_fallback_bound_llm(self) -> Any | None:
        if self._custom_llm is not None:
            return None
        fallback = self.settings.groq_fallback_model.strip()
        if not fallback or fallback == self.settings.groq_model:
            return None
        return self._get_llm(model_override=fallback).bind_tools(self.tools)

    def _indexed_sources_summary(self, tenant_id: str | None = None) -> str:
        sources = self.retriever.bm25_store.sources_for_tenant(tenant_id=tenant_id)
        return ", ".join(sources) if sources else "None currently indexed"

    @staticmethod
    def _window_messages(
        messages: list[Any], max_chars: int = 12000, max_turns: int = 6
    ) -> list[Any]:
        """Keep recent whole Human->Assistant turns within Groq's 8K TPM window without splitting tool calls."""
        turns: list[list[Any]] = []
        current: list[Any] = []
        for msg in messages:
            if isinstance(msg, SystemMessage):
                continue
            if isinstance(msg, HumanMessage) and current:
                turns.append(current)
                current = [msg]
            else:
                current.append(msg)
        if current:
            turns.append(current)

        selected: list[list[Any]] = []
        total_chars = 0
        for turn in reversed(turns[-max_turns:]):
            turn_chars = sum(len(str(getattr(m, "content", ""))) for m in turn)
            if selected and (total_chars + turn_chars > max_chars):
                break
            selected.append(turn)
            total_chars += turn_chars

        selected.reverse()
        flattened: list[Any] = []
        for turn in selected:
            flattened.extend(turn)
        return flattened

    def _build_graph(self, checkpointer: Any, tenant_id: str | None = None) -> Any:
        bound_llm = self._get_bound_llm()

        def agent_node(state: AgentState) -> dict[str, Any]:
            active_tenant = state.get("tenant_id") or tenant_id
            system_text = (
                f"{SYSTEM_PROMPT}\n\n"
                f"Currently indexed local documents (always searchable via `document_search`): "
                f"{self._indexed_sources_summary(tenant_id=active_tenant)}"
            )
            windowed = self._window_messages(list(state["messages"]))
            messages = [SystemMessage(content=system_text), *windowed]
            try:
                response = bound_llm.invoke(messages)
            except Exception as exc:
                err_str = str(exc)
                if "rate_limit_exceeded" in err_str or "429" in err_str or "413" in err_str:
                    fallback_llm = self._get_fallback_bound_llm()
                    if fallback_llm is not None:
                        response = fallback_llm.invoke(messages)
                    else:
                        raise
                else:
                    raise
            return {"messages": [response]}

        tool_node = ToolNode(self.tools)

        builder = StateGraph(AgentState)
        builder.add_node("agent", agent_node)
        builder.add_node("tools", tool_node)
        builder.add_edge(START, "agent")
        builder.add_conditional_edges("agent", tools_condition)
        builder.add_edge("tools", "agent")

        return builder.compile(checkpointer=checkpointer)

    @staticmethod
    def _extract_turn_details(
        new_messages: list[Any],
    ) -> tuple[str, list[str], list[ToolCallDetail]]:
        tools_used: list[str] = []
        tool_calls_detail: list[ToolCallDetail] = []
        answer = ""

        tool_outputs_by_id: dict[str, str] = {}
        for msg in new_messages:
            if isinstance(msg, ToolMessage):
                tool_outputs_by_id[msg.tool_call_id] = str(msg.content)

        for msg in new_messages:
            if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                for tc in msg.tool_calls:
                    t_name = tc.get("name", "unknown")
                    if t_name not in tools_used:
                        tools_used.append(t_name)
                    tc_id = tc.get("id", "")
                    raw_out = tool_outputs_by_id.get(tc_id, "")
                    preview = raw_out[:600] + ("..." if len(raw_out) > 600 else "")
                    tool_calls_detail.append(
                        ToolCallDetail(
                            tool_name=t_name,
                            args=dict(tc.get("args", {})),
                            output_preview=preview,
                        )
                    )

        for msg in reversed(new_messages):
            if isinstance(msg, AIMessage) and msg.content:
                answer = msg.content if isinstance(msg.content, str) else str(msg.content)
                break

        return answer, tools_used, tool_calls_detail

    def chat(
        self,
        query: str,
        thread_id: str = "default",
        retrieval_mode: RetrievalMode | None = None,
        tenant_id: str | None = None,
    ) -> AgentResponse:
        """Invoke the LangGraph agent for one user turn with persistent SQLite memory."""
        safety = inspect_prompt_safety(query)
        if not safety.allowed:
            return AgentResponse(
                answer=safety.reason,
                thread_id=thread_id,
                retrieval_mode=retrieval_mode or self.settings.retrieval_mode,
                model_name=self.settings.groq_model,
            )

        clean_query = redact_sensitive_text(query)
        active_mode: RetrievalMode = retrieval_mode or self.settings.retrieval_mode
        set_retrieval_context(active_mode, tenant_id=tenant_id)
        capture_id, captured_chunks = register_chunk_capture()
        self.session_store.ensure_thread(thread_id)

        start_time = time.perf_counter()
        success = True
        tools_used: list[str] = []
        tool_calls_detail: list[ToolCallDetail] = []
        answer = ""

        config: dict[str, Any] = {
            "configurable": {
                "thread_id": thread_id,
                "retrieval_mode": active_mode,
                "tenant_id": tenant_id,
                "run_capture_id": capture_id,
            },
            "tags": ["multi-source-agentic-rag", f"mode:{active_mode}"],
            "metadata": {
                "thread_id": thread_id,
                "tenant_id": tenant_id or "default",
                "retrieval_mode": active_mode,
                "model": self.settings.groq_model,
            },
            "run_name": "MultiSourceAgenticRAG",
        }

        try:
            with create_sqlite_checkpointer(
                self.sqlite_db_path, database_url=self.settings.database_url
            ) as checkpointer:
                graph = self._build_graph(checkpointer, tenant_id=tenant_id)
                pre_state = graph.get_state({"configurable": {"thread_id": thread_id}})
                prev_len = len(pre_state.values.get("messages", [])) if pre_state and pre_state.values else 0

                result = graph.invoke(
                    {
                        "messages": [HumanMessage(content=clean_query)],
                        "retrieval_mode": active_mode,
                        "tenant_id": tenant_id or "",
                    },
                    config=config,
                )

                new_messages = result.get("messages", [])[prev_len:]
                answer, tools_used, tool_calls_detail = self._extract_turn_details(new_messages)

            self.session_store.touch_thread(
                thread_id=thread_id,
                user_query=clean_query,
                increment_messages=2,
            )
        except Exception:
            success = False
            raise
        finally:
            unregister_chunk_capture(capture_id)
            latency = time.perf_counter() - start_time
            self.telemetry.record_run(
                thread_id=thread_id,
                retrieval_mode=active_mode,
                model_name=self.settings.groq_model,
                latency_seconds=latency,
                tools_used=tools_used,
                success=success,
            )

        return AgentResponse(
            answer=answer,
            thread_id=thread_id,
            retrieval_mode=active_mode,
            tools_used=tools_used,
            tool_calls_detail=tool_calls_detail,
            retrieved_chunks=captured_chunks,
            latency_seconds=round(latency, 3),
            model_name=self.settings.groq_model,
            langsmith_enabled=bool(self.langsmith_status.get("enabled")),
        )

    def stream_chat(
        self,
        query: str,
        thread_id: str = "default",
        retrieval_mode: RetrievalMode | None = None,
        tenant_id: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream real LangGraph status updates, tool events, token deltas, and final trace over SSE."""
        safety = inspect_prompt_safety(query)
        if not safety.allowed:
            yield {"type": "token", "content": safety.reason}
            yield {
                "type": "done",
                "answer": safety.reason,
                "thread_id": thread_id,
                "retrieval_mode": retrieval_mode or self.settings.retrieval_mode,
                "tools_used": [],
                "tool_calls_detail": [],
                "retrieved_chunks": [],
                "latency_seconds": 0.0,
                "model_name": self.settings.groq_model,
            }
            return

        clean_query = redact_sensitive_text(query)
        active_mode: RetrievalMode = retrieval_mode or self.settings.retrieval_mode
        set_retrieval_context(active_mode, tenant_id=tenant_id)
        capture_id, captured_chunks = register_chunk_capture()
        self.session_store.ensure_thread(thread_id)

        start_time = time.perf_counter()
        success = True
        tools_used: list[str] = []
        tool_calls_detail: list[ToolCallDetail] = []
        streamed_text = ""

        config: dict[str, Any] = {
            "configurable": {
                "thread_id": thread_id,
                "retrieval_mode": active_mode,
                "tenant_id": tenant_id,
                "run_capture_id": capture_id,
            },
            "tags": ["multi-source-agentic-rag", f"mode:{active_mode}"],
            "metadata": {
                "thread_id": thread_id,
                "tenant_id": tenant_id or "default",
                "retrieval_mode": active_mode,
                "model": self.settings.groq_model,
            },
            "run_name": "MultiSourceAgenticRAG",
        }

        yield {"type": "status", "message": "Analyzing query & planning tools..."}

        try:
            with create_sqlite_checkpointer(
                self.sqlite_db_path, database_url=self.settings.database_url
            ) as checkpointer:
                graph = self._build_graph(checkpointer, tenant_id=tenant_id)
                pre_state = graph.get_state({"configurable": {"thread_id": thread_id}})
                prev_len = len(pre_state.values.get("messages", [])) if pre_state and pre_state.values else 0

                for event in graph.stream(
                    {
                        "messages": [HumanMessage(content=clean_query)],
                        "retrieval_mode": active_mode,
                        "tenant_id": tenant_id or "",
                    },
                    config=config,
                    stream_mode=["messages", "updates"],
                ):
                    if not isinstance(event, tuple) or len(event) != 2:
                        continue
                    mode, payload = event
                    if mode == "messages":
                        msg_chunk, meta = payload
                        if meta.get("langgraph_node") == "agent" and isinstance(msg_chunk, AIMessageChunk):
                            if msg_chunk.content and not getattr(msg_chunk, "tool_call_chunks", None):
                                token_str = (
                                    msg_chunk.content
                                    if isinstance(msg_chunk.content, str)
                                    else str(msg_chunk.content)
                                )
                                streamed_text += token_str
                                yield {"type": "token", "content": token_str}
                    elif mode == "updates" and isinstance(payload, dict):
                        if "agent" in payload:
                            agent_msgs = payload["agent"].get("messages", [])
                            for am in agent_msgs:
                                if getattr(am, "tool_calls", None):
                                    for tc in am.tool_calls:
                                        yield {
                                            "type": "tool_start",
                                            "tool": tc.get("name", "unknown"),
                                            "args": dict(tc.get("args", {})),
                                        }
                        if "tools" in payload:
                            tool_msgs = payload["tools"].get("messages", [])
                            for tm in tool_msgs:
                                raw_out = str(getattr(tm, "content", ""))
                                yield {
                                    "type": "tool_end",
                                    "tool": getattr(tm, "name", "tool"),
                                    "output_preview": raw_out[:350] + ("..." if len(raw_out) > 350 else ""),
                                }

                post_state = graph.get_state({"configurable": {"thread_id": thread_id}})
                all_messages = post_state.values.get("messages", []) if post_state and post_state.values else []
                new_messages = all_messages[prev_len:]
                final_answer, tools_used, tool_calls_detail = self._extract_turn_details(new_messages)
                if not streamed_text and final_answer:
                    streamed_text = final_answer
                    yield {"type": "token", "content": final_answer}

            self.session_store.touch_thread(
                thread_id=thread_id,
                user_query=clean_query,
                increment_messages=2,
            )
        except Exception as exc:
            success = False
            yield {"type": "error", "message": str(exc)}
            raise
        finally:
            unregister_chunk_capture(capture_id)
            latency = time.perf_counter() - start_time
            self.telemetry.record_run(
                thread_id=thread_id,
                retrieval_mode=active_mode,
                model_name=self.settings.groq_model,
                latency_seconds=latency,
                tools_used=tools_used,
                success=success,
            )

        yield {
            "type": "done",
            "answer": streamed_text,
            "thread_id": thread_id,
            "retrieval_mode": active_mode,
            "tools_used": tools_used,
            "tool_calls_detail": [
                {
                    "tool_name": tc.tool_name,
                    "args": tc.args,
                    "output_preview": tc.output_preview,
                }
                for tc in tool_calls_detail
            ],
            "retrieved_chunks": [
                {
                    "chunk_id": c.chunk_id,
                    "source": c.metadata.get("source", "unknown"),
                    "page": c.metadata.get("page", 1),
                    "stage": c.retrieval_stage,
                    "dense_score": c.dense_score,
                    "sparse_score": c.sparse_score,
                    "rrf_score": c.rrf_score,
                    "rerank_score": c.rerank_score,
                    "content": c.content[:450],
                }
                for c in captured_chunks
            ],
            "latency_seconds": round(latency, 3),
            "model_name": self.settings.groq_model,
            "langsmith_enabled": bool(self.langsmith_status.get("enabled")),
        }

    def get_history(self, thread_id: str) -> list[dict[str, str]]:
        """Retrieve persisted user/assistant conversation turns for a thread."""
        with create_sqlite_checkpointer(
            self.sqlite_db_path, database_url=self.settings.database_url
        ) as checkpointer:
            builder = StateGraph(AgentState)
            builder.add_node("agent", lambda s: s)
            builder.add_edge(START, "agent")
            builder.add_edge("agent", END)
            graph = builder.compile(checkpointer=checkpointer)
            snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})

        if not snapshot or not snapshot.values:
            return []

        history: list[dict[str, str]] = []
        for msg in snapshot.values.get("messages", []):
            if isinstance(msg, HumanMessage):
                history.append({"role": "user", "content": str(msg.content)})
            elif isinstance(msg, AIMessage) and msg.content and not getattr(msg, "tool_calls", None):
                history.append({"role": "assistant", "content": str(msg.content)})
        return history

    def delete_thread(self, thread_id: str) -> None:
        """Delete thread metadata and persisted LangGraph checkpoints (SQLite or Postgres)."""
        self.session_store.delete_thread(thread_id)
        if self.settings.database_url.strip() and not self.settings.database_url.strip().startswith("sqlite"):
            with create_sqlite_checkpointer(
                self.sqlite_db_path, database_url=self.settings.database_url
            ) as saver:
                if hasattr(saver, "delete_thread"):
                    saver.delete_thread(thread_id)
