# Multi-Source Agentic RAG System

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C.svg)](https://langchain-ai.github.io/langgraph/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20GPT--OSS%20120B-F55036.svg)](https://groq.com/)
[![ChromaDB](https://img.shields.io/badge/Vector%20Store-ChromaDB%20%2B%20BM25-FF6F00.svg)](https://www.trychroma.com/)
[![RAGAS](https://img.shields.io/badge/Evaluation-RAGAS-6E56CF.svg)](https://docs.ragas.io/)
[![LangSmith](https://img.shields.io/badge/Observability-LangSmith-10B981.svg)](https://smith.langchain.com/)

A production-structured **Multi-Source Agentic RAG** system built with **LangGraph** and **Groq (`openai/gpt-oss-120b`)**. Instead of forcing every query through a static single-vector lookup, the agent autonomously plans and routes across five specialized tools—internal hybrid document search, live web search, Wikipedia, real-time stock market data, and deterministic AST-based math—while persisting multi-turn state in **SQLite** and tracing every execution step in **LangSmith**.

---

## Why This Architecture?

Standard vector-only RAG pipelines break down quickly on real user workflows:

1. **Exact identifiers get buried in dense search**: Product SKUs (`AUR-RAG-PRO`), policy codes (`SEV-1`), and configuration parameters (`k=60`) often rank below broadly similar paragraphs when relying solely on cosine similarity.
2. **Enterprise questions span multiple sources**: A user asking *"What was Aurora's FY2025 revenue, and what is NVIDIA's current stock price compared to that?"* needs internal document retrieval, live market data, and exact arithmetic—not a hallucinated guess.
3. **Stateless chatbots forget context**: Multi-step analytical sessions need durable thread checkpoints that survive process restarts.
4. **You can't improve what you don't measure**: Retrieval changes must be evaluated systematically across identical test sets rather than eyeballed.

This repository addresses all four with a modular pipeline you can run via **Streamlit** or a **Rich CLI**, inspect via **LangSmith**, and benchmark across three progressive retrieval stages using **RAGAS**.

---

## System Architecture

```mermaid
flowchart TD
    User([User Query + thread_id]) --> AgentGraph[LangGraph StateGraph]
    AgentGraph <-->|WAL Checkpoints| SQLite[(SQLite SqliteSaver\nconversations.db)]
    AgentGraph --> LLM[ChatGroq\nopenai/gpt-oss-120b]

    LLM -->|Autonomous Tool Call| Router{tools_condition}
    Router -->|Final Answer| Response([Grounded Response + Citations])

    Router --> T1[document_search]
    Router --> T2[web_search\nTavily / DuckDuckGo]
    Router --> T3[wikipedia_search]
    Router --> T4[stock_price\nyfinance]
    Router --> T5[calculator\nSafe AST Evaluator]

    subgraph "3-Stage Hybrid Retrieval"
        T1 --> Dense[(ChromaDB\nBAAI/bge-small-en-v1.5)]
        T1 --> Sparse[(BM25Okapi\nbm25_index.json)]
        Dense & Sparse --> RRF[Weighted RRF Fusion\nk=60, 0.55 / 0.45]
        RRF --> Rerank[Cross-Encoder Reranker\nms-marco-MiniLM-L-6-v2]
    end

    AgentGraph -.->|Traces & Latency| LangSmith[LangSmith + Local telemetry.db]
```

---

## Key Engineering Decisions

| Component | Implementation | Rationale |
|---|---|---|
| **Agent Loop** | Cyclic `StateGraph` (`START → agent → tools → agent`) | Allows multi-step tool chaining (e.g., fetch financial metric → compute YoY % via `calculator`) before generating the final answer. |
| **LLM Backbone** | `ChatGroq(model="openai/gpt-oss-120b")` | Fast tool-calling inference via Groq LPU hardware keeps end-to-end multi-step agent latency low. |
| **Hybrid Fusion** | Weighted Reciprocal Rank Fusion (`k=60`, `0.55` dense / `0.45` sparse) | RRF is scale-invariant—unlike raw score averaging, it cleanly combines unbounded BM25 scores with bounded Chroma cosine similarities. |
| **Reranking Stage** | `cross-encoder/ms-marco-MiniLM-L-6-v2` on top-12 candidates → top-4 | Running cross-attention over 12 candidates instead of the whole corpus delivers strong ranking precision with minimal CPU overhead. |
| **Small-Corpus BM25 Guard** | Overlap fallback in `BM25Store.search` | Standard `BM25Okapi` IDF drops to `≤ 0` when a term appears in ≥50% of a tiny corpus; an overlap tie-breaker keeps exact keyword matching reliable at any scale. |
| **Math Safety** | Python `ast.parse(..., mode="eval")` whitelist | Evaluates arithmetic, powers, logs, and trig functions deterministically with zero `eval()` code-injection risk. |
| **Conversational Memory** | `langgraph-checkpoint-sqlite` (`SqliteSaver`) + `SessionStore` | Separates raw LangGraph graph state (`checkpoints`/`writes`) from lightweight UI thread metadata (title, timestamps, message count). |
| **Observability** | LangSmith (`LANGCHAIN_TRACING_V2`) + `TelemetryTracker` | Sends full distributed spans to LangSmith when configured while persisting local P50/P95 latency and tool-selection counts in SQLite. |

---

## Repository Layout

```text
Multi-RAG/
├── app.py                              # Streamlit UI (Chat, Execution Traces, RAGAS & Telemetry Dashboard)
├── pyproject.toml                      # Project metadata & pytest configuration
├── requirements.txt                    # Pinned minimum dependency bounds
├── .env.example                        # Environment template (Groq, LangSmith, Tavily, retrieval params)
├── data/
│   ├── documents/                      # Sample enterprise corpus (RAG spec, Q4 financials, security SLA)
│   └── eval/
│       └── eval_dataset.json           # Golden QA pairs with ground-truth answers & expected sources
├── reports/                            # Output directory for JSON & Markdown evaluation comparisons
├── scripts/
│   ├── cli.py                          # Interactive Rich terminal chatbot with thread switching
│   ├── ingest.py                       # Document loader, chunker & dual ChromaDB/BM25 indexer
│   └── run_evaluation.py               # 3-stage RAGAS & retrieval diagnostic runner
├── src/
│   ├── config.py                       # Pydantic Settings & LangSmith env bootstrap
│   ├── agent/
│   │   ├── graph.py                    # MultiSourceAgenticRAG orchestration & trace capture
│   │   ├── prompts.py                  # Tool-selection system instructions
│   │   └── state.py                    # AgentState (MessagesState + retrieval_mode)
│   ├── evaluation/
│   │   └── ragas_eval.py               # Evaluates similarity vs hybrid vs hybrid_rerank
│   ├── memory/
│   │   └── session_store.py            # SqliteSaver factory & SQLite thread metadata manager
│   ├── observability/
│   │   └── langsmith_utils.py          # LangSmith client stats + local P50/P95 TelemetryTracker
│   ├── retrieval/
│   │   ├── bm25_store.py               # Tokenized BM25Okapi index with JSON persistence
│   │   ├── hybrid_retriever.py         # Unified 3-mode retriever (similarity | hybrid | hybrid_rerank)
│   │   └── ingest.py                   # PDF, Markdown, TXT, and CSV loaders + chunk ID generation
│   └── tools/
│       ├── calculator.py               # Safe AST math evaluator
│       ├── document_tool.py            # ContextVar-aware hybrid retrieval tool
│       ├── stock_tool.py               # yfinance ticker & fundamentals lookup
│       ├── web_search_tool.py          # Tavily + DuckDuckGo fallback web search
│       └── wikipedia_tool.py           # Wikipedia summary lookup with disambiguation handling
└── tests/                              # Unit & integration tests (offline-safe via deterministic mocks)
```

---

## Getting Started

### 1. Set Up Python Environment

Python **3.11 or 3.12** is recommended (`uv` handles environment creation cleanly):

```bash
git clone https://github.com/nivrutti1113/Multi-Source-Agentic-RAG-System.git
cd Multi-Source-Agentic-RAG-System

uv venv --python 3.12 .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# Linux / macOS
# source .venv/bin/activate

uv pip install -r requirements.txt
```

### 2. Configure API Keys

```bash
cp .env.example .env
```

Update `.env`:

| Variable | Required | Purpose |
|---|---|---|
| `GROQ_API_KEY` | Yes (live chat & RAGAS judge) | Authenticates `openai/gpt-oss-120b` via Groq |
| `LANGCHAIN_API_KEY` | Optional | Enables LangSmith remote trace & latency analytics |
| `TAVILY_API_KEY` | Optional | Uses Tavily for web search (falls back to DuckDuckGo automatically if blank) |

### 3. Ingest the Knowledge Base

The repo includes a sample enterprise corpus in `data/documents/` (architecture specs, Q4 financial report, and security SLA policy). Index them into ChromaDB and BM25:

```bash
python scripts/ingest.py
```

To index your own files, drop `.pdf`, `.md`, `.txt`, or `.csv` files into `data/documents/` (or upload directly through the Streamlit sidebar) and re-run ingestion.

---

## Running the Application

### Option A: Streamlit Web Interface

```bash
streamlit run app.py
```

Features inside the UI:
- **Persistent SQLite Threads**: Create, switch, or delete threads from the sidebar; full conversation state reloads cleanly across restarts.
- **Live Retrieval Strategy Switching**: Toggle between `hybrid_rerank`, `hybrid`, and `similarity` per turn to inspect retrieval differences.
- **Execution Trace Expander**: Inspect every tool called (`document_search`, `web_search`, `wikipedia_search`, `stock_price`, `calculator`), arguments passed, chunk provenance, dense/RRF/rerank scores, and end-to-end turn latency.
- **Evaluation & Telemetry Tab**: Run 3-stage evaluations, visualize metric charts, and monitor P50/P95 latency from LangSmith and local SQLite telemetry.

### Option B: Interactive Terminal CLI

```bash
python scripts/cli.py --thread-id demo-session --mode hybrid_rerank
```

In-chat commands:
- `/mode <similarity|hybrid|hybrid_rerank>` — switch retrieval strategy live
- `/threads` — list all persisted SQLite conversation threads
- `/history` — print checkpointed messages for the current thread
- `/quit` — exit

---

## 3-Stage RAGAS Evaluation

`scripts/run_evaluation.py` benchmarks the retrieval pipeline across all three configurations (`similarity`, `hybrid`, and `hybrid_rerank`) against `data/eval/eval_dataset.json`:

```bash
# Full RAGAS evaluation (Context Precision, Context Recall, Faithfulness, Answer Relevancy)
# Requires GROQ_API_KEY
python scripts/run_evaluation.py

# Fast offline retrieval diagnostics (Source Hit@k, Term Recall, MRR, retrieval latency)
# Runs locally with zero API calls
python scripts/run_evaluation.py --retrieval-only
```

Generated comparison tables are written to:
- `reports/ragas_comparison.json`
- `reports/ragas_comparison.md`

---

## Testing & Verification

The test suite uses deterministic test embeddings, a lightweight mock reranker, and a mock tool-routing LLM so every core behavior—AST math safety, document chunking, BM25 persistence, 3-stage hybrid retrieval, SQLite thread persistence across fresh agent instances, P50/P95 telemetry aggregation, and 3-stage evaluation reporting—can be verified offline:

```bash
pytest -v
```

---

## Tech Stack

- **Agent Orchestration**: `langgraph`, `langgraph-checkpoint-sqlite`, `langchain-core`
- **Inference**: `langchain-groq` (`openai/gpt-oss-120b`)
- **Retrieval & Reranking**: `chromadb`, `langchain-chroma`, `rank-bm25`, `sentence-transformers` (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`)
- **Tools**: `duckduckgo-search`, `tavily-python`, `wikipedia`, `yfinance`, Python `ast`
- **Evaluation & Observability**: `ragas`, `datasets`, `langsmith`
- **Interface & CLI**: `streamlit`, `rich`, `pydantic-settings`
