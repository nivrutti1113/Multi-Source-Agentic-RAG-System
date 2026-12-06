"""LangGraph state definition for the Multi-Source Agentic RAG system."""

from __future__ import annotations

from langgraph.graph import MessagesState


class AgentState(MessagesState):
    """Conversational state persisted by SQLite checkpointer across turns."""

    retrieval_mode: str
    tenant_id: str
