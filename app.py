"""Streamlit web interface for the Multi-Source Agentic RAG System."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from src.agent.graph import MultiSourceAgenticRAG
from src.config import PROJECT_ROOT, RetrievalMode, get_settings
from src.observability.langsmith_utils import fetch_langsmith_stats

st.set_page_config(
    page_title="Multi-Source Agentic RAG",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource
def load_agent() -> MultiSourceAgenticRAG:
    settings = get_settings()
    agent = MultiSourceAgenticRAG(settings=settings)
    if agent.retriever.collection_count() == 0:
        agent.retriever.ingest_directory(reset=False)
    return agent


def main() -> None:
    settings = get_settings()
    agent = load_agent()

    if "active_thread_id" not in st.session_state:
        existing = agent.session_store.list_threads(limit=1)
        if existing:
            st.session_state.active_thread_id = existing[0].thread_id
        else:
            st.session_state.active_thread_id = agent.session_store.create_thread("Initial Session")

    if "turn_traces" not in st.session_state:
        st.session_state.turn_traces = {}

    # ---------------- Sidebar ----------------
    with st.sidebar:
        st.title("⚙️ System Controls")
        st.caption(f"LLM: `{settings.groq_model}`")

        # Conversation Threads (SQLite)
        st.subheader("💬 Persistent Threads (SQLite)")
        if st.button("➕ New Conversation", use_container_width=True):
            new_id = agent.session_store.create_thread("New Conversation")
            st.session_state.active_thread_id = new_id
            st.rerun()

        threads = agent.session_store.list_threads()
        if threads:
            thread_map = {t.thread_id: f"{t.title} ({t.message_count} msgs)" for t in threads}
            thread_ids = list(thread_map.keys())
            current_idx = (
                thread_ids.index(st.session_state.active_thread_id)
                if st.session_state.active_thread_id in thread_ids
                else 0
            )
            selected_tid = st.selectbox(
                "Select Thread",
                options=thread_ids,
                index=current_idx,
                format_func=lambda tid: thread_map[tid],
            )
            st.session_state.active_thread_id = selected_tid

            if st.button("🗑️ Delete Active Thread", use_container_width=True):
                agent.session_store.delete_thread(selected_tid)
                remaining = agent.session_store.list_threads(limit=1)
                st.session_state.active_thread_id = (
                    remaining[0].thread_id
                    if remaining
                    else agent.session_store.create_thread("New Conversation")
                )
                st.rerun()

        st.divider()

        # Retrieval Mode
        st.subheader("🔍 Retrieval Pipeline")
        retrieval_mode: RetrievalMode = st.selectbox(
            "Active Strategy",
            options=["hybrid_rerank", "hybrid", "similarity"],
            index=0,
            help=(
                "similarity: ChromaDB dense search | "
                "hybrid: ChromaDB + BM25 RRF | "
                "hybrid_rerank: Hybrid RRF + Cross-Encoder Reranking"
            ),
        )

        docs_dir = settings.resolve_path(settings.documents_dir)
        docs_dir.mkdir(parents=True, exist_ok=True)
        doc_files = sorted(
            p.name
            for p in docs_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in {".pdf", ".md", ".txt", ".csv"}
        )

        st.caption(
            f"Indexed chunks: **{agent.retriever.collection_count()}** across **{len(doc_files)}** files"
        )
        with st.expander(f"📄 Knowledge Base Files ({len(doc_files)})", expanded=False):
            if doc_files:
                for fname in doc_files:
                    st.caption(f"• `{fname}`")
                sample_names = {
                    "aurora_q4_financial_report.md",
                    "rag_architecture_spec.md",
                    "security_and_compliance_policy.md",
                }
                if any(f in sample_names for f in doc_files):
                    if st.button("🧹 Remove Sample Docs", use_container_width=True):
                        for sname in sample_names:
                            spath = docs_dir / sname
                            if spath.exists():
                                spath.unlink()
                        with st.spinner("Re-indexing remaining documents..."):
                            agent.retriever.ingest_directory(reset=True)
                        st.rerun()
            else:
                st.caption("No documents yet. Upload a PDF/MD/TXT/CSV below.")

        uploaded_files = st.file_uploader(
            "Upload Documents (PDF, MD, TXT, CSV)",
            type=["pdf", "md", "txt", "csv"],
            accept_multiple_files=True,
        )
        if "ingested_upload_keys" not in st.session_state:
            st.session_state.ingested_upload_keys = set()

        if uploaded_files:
            new_uploads = [
                uf
                for uf in uploaded_files
                if f"{uf.name}:{uf.size}" not in st.session_state.ingested_upload_keys
            ]
            if new_uploads:
                for uf in new_uploads:
                    dest = docs_dir / Path(uf.name).name
                    dest.write_bytes(uf.getvalue())
                    st.session_state.ingested_upload_keys.add(f"{uf.name}:{uf.size}")
                with st.spinner(f"Auto-indexing {len(new_uploads)} uploaded file(s) into ChromaDB & BM25..."):
                    count = agent.retriever.ingest_directory(reset=True)
                st.success(f"Auto-indexed {len(new_uploads)} file(s) ({count} total chunks)!")
                st.rerun()

        if st.button("🔄 Re-index Knowledge Base", use_container_width=True):
            with st.spinner("Re-indexing data/documents..."):
                count = agent.retriever.ingest_directory(reset=True)
            st.success(f"Indexed {count} chunks.")
            st.rerun()

        st.divider()

        # Observability Summary
        st.subheader("📡 Observability")
        ls_on = agent.langsmith_status.get("enabled", False)
        st.write(f"LangSmith Tracing: **{'Enabled' if ls_on else 'Local Fallback'}**")
        st.caption(f"Project: `{settings.langchain_project}`")
        local_stats = agent.telemetry.get_summary()
        col_a, col_b = st.columns(2)
        col_a.metric("Local Runs", local_stats.total_runs)
        col_b.metric("P50 Latency", f"{local_stats.p50_seconds:.2f}s")

    # ---------------- Main Workspace ----------------
    st.header("🧠 Multi-Source Agentic RAG System")
    st.caption(
        "LangGraph + Groq GPT-OSS 120B | Autonomous Tool Routing: "
        "`document_search` · `web_search` · `wikipedia_search` · `stock_price` · `calculator`"
    )

    tab_chat, tab_eval = st.tabs(["💬 Agentic Chat", "📊 RAGAS Evaluation & LangSmith Telemetry"])

    with tab_chat:
        active_tid = st.session_state.active_thread_id
        history = agent.get_history(active_tid)

        for idx, msg in enumerate(history):
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                trace_key = f"{active_tid}:{idx}"
                if msg["role"] == "assistant" and trace_key in st.session_state.turn_traces:
                    _render_trace_expander(st.session_state.turn_traces[trace_key])

        prompt = st.chat_input(
            "Ask across internal docs, live web, Wikipedia, stock prices, or math..."
        )
        if prompt:
            with st.chat_message("user"):
                st.markdown(prompt)

            with st.chat_message("assistant"):
                with st.spinner("Routing tools and synthesizing grounded answer..."):
                    try:
                        res = agent.chat(
                            query=prompt,
                            thread_id=active_tid,
                            retrieval_mode=retrieval_mode,
                        )
                        st.markdown(res.answer)
                        trace_payload = {
                            "tools_used": res.tools_used,
                            "latency_seconds": res.latency_seconds,
                            "retrieval_mode": res.retrieval_mode,
                            "tool_calls": [
                                {
                                    "tool": tc.tool_name,
                                    "args": tc.args,
                                    "output_preview": tc.output_preview,
                                }
                                for tc in res.tool_calls_detail
                            ],
                            "chunks": [
                                {
                                    "source": c.metadata.get("source", "unknown"),
                                    "page": c.metadata.get("page", 1),
                                    "stage": c.retrieval_stage,
                                    "dense": c.dense_score,
                                    "sparse": c.sparse_score,
                                    "rrf": c.rrf_score,
                                    "rerank": c.rerank_score,
                                    "content": c.content[:350],
                                }
                                for c in res.retrieved_chunks
                            ],
                        }
                        # Assistant message index after update
                        new_hist_len = len(agent.get_history(active_tid))
                        if new_hist_len > 0:
                            st.session_state.turn_traces[f"{active_tid}:{new_hist_len - 1}"] = trace_payload
                        _render_trace_expander(trace_payload)
                    except Exception as exc:
                        st.error(f"Agent execution failed: {exc}")

    with tab_eval:
        st.subheader("3-Stage RAGAS Pipeline Comparison")
        st.write(
            "Compares **Similarity Search (ChromaDB)** vs **Hybrid Retrieval (ChromaDB + BM25 RRF)** "
            "vs **Hybrid + Cross-Encoder Reranking** across `eval_dataset.json`."
        )

        btn_col1, btn_col2 = st.columns(2)
        with btn_col1:
            if st.button("⚡ Run Offline Retrieval Diagnostics (3 Stages)", use_container_width=True):
                with st.spinner("Running 3-stage deterministic retrieval diagnostics..."):
                    from src.evaluation.ragas_eval import run_three_stage_evaluation

                    run_three_stage_evaluation(
                        settings=settings,
                        retriever=agent.retriever,
                        retrieval_only=True,
                    )
                st.success("Offline 3-stage diagnostics completed!")
        with btn_col2:
            if st.button("🧪 Run Full 3-Stage RAGAS Eval (Groq LLM)", use_container_width=True):
                with st.spinner("Running full RAGAS evaluation across 3 retrieval pipelines..."):
                    try:
                        from src.evaluation.ragas_eval import run_three_stage_evaluation

                        run_three_stage_evaluation(
                            settings=settings,
                            retriever=agent.retriever,
                            retrieval_only=False,
                        )
                        st.success("Full RAGAS evaluation saved to reports/ragas_comparison.json!")
                    except Exception as exc:
                        st.error(f"RAGAS evaluation error: {exc}")

        report_file = PROJECT_ROOT / "reports" / "ragas_comparison.json"
        if report_file.exists():
            report_data = json.loads(report_file.read_text(encoding="utf-8"))
            stages = report_data.get("stages", [])
            if stages:
                df = pd.DataFrame(
                    [
                        {
                            "Pipeline Stage": s["mode"],
                            "Context Precision": s.get("context_precision"),
                            "Context Recall": s.get("context_recall"),
                            "Faithfulness": s.get("faithfulness"),
                            "Answer Relevancy": s.get("answer_relevancy"),
                            "Source Hit@k": s.get("source_hit_rate"),
                            "Term Recall": s.get("term_recall"),
                            "MRR": s.get("mrr"),
                            "Avg Retrieval (ms)": s.get("avg_retrieval_ms"),
                        }
                        for s in stages
                    ]
                )
                st.dataframe(df, use_container_width=True, hide_index=True)

                chart_cols = [
                    c
                    for c in ["Context Precision", "Context Recall", "Source Hit@k", "Term Recall", "MRR"]
                    if df[c].notna().any()
                ]
                if chart_cols:
                    st.bar_chart(df.set_index("Pipeline Stage")[chart_cols])
        else:
            st.info("No evaluation report generated yet. Click a button above or run `python scripts/run_evaluation.py`.")

        st.divider()
        st.subheader("LangSmith & Local Latency Telemetry")
        if st.button("🔄 Refresh LangSmith Remote Stats"):
            ls_stats = fetch_langsmith_stats(settings)
            if ls_stats:
                st.json(
                    {
                        "source": ls_stats.source,
                        "total_runs": ls_stats.total_runs,
                        "p50_seconds": ls_stats.p50_seconds,
                        "p95_seconds": ls_stats.p95_seconds,
                        "mean_seconds": ls_stats.mean_seconds,
                        "success_rate": ls_stats.success_rate,
                    }
                )
            else:
                st.warning("LangSmith API key not configured or no remote runs reachable.")

        recent = agent.telemetry.get_recent_runs(limit=20)
        if recent:
            st.dataframe(pd.DataFrame(recent), use_container_width=True, hide_index=True)


def _render_trace_expander(trace: dict[str, Any]) -> None:
    tools = ", ".join(trace.get("tools_used") or []) or "direct_llm"
    label = (
        f"🔎 Execution Trace — Tools: `{tools}` | "
        f"Mode: `{trace.get('retrieval_mode')}` | "
        f"Latency: `{trace.get('latency_seconds')}s`"
    )
    with st.expander(label, expanded=False):
        for tc in trace.get("tool_calls", []):
            st.markdown(f"**Tool `{tc['tool']}`** — args: `{tc['args']}`")
            st.code(tc["output_preview"], language="text")
        chunks = trace.get("chunks", [])
        if chunks:
            st.markdown("**Retrieved Document Chunks**")
            for c in chunks:
                st.caption(
                    f"Source: `{c['source']}` (p.{c['page']}) | stage={c['stage']} | "
                    f"dense={c['dense']} | rrf={c['rrf']} | rerank={c['rerank']}"
                )
                st.text(c["content"])


if __name__ == "__main__":
    main()
