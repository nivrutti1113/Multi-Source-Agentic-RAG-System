# Multi-Source Agentic RAG System

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C.svg)](https://langchain-ai.github.io/langgraph/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20GPT--OSS%20120B-F55036.svg)](https://groq.com/)
[![ChromaDB](https://img.shields.io/badge/Vector%20Store-ChromaDB%20%2B%20BM25-FF6F00.svg)](https://www.trychroma.com/)
[![RAGAS](https://img.shields.io/badge/Evaluation-RAGAS-6E56CF.svg)](https://docs.ragas.io/)
[![LangSmith](https://img.shields.io/badge/Observability-LangSmith-10B981.svg)](https://smith.langchain.com/)

A production-structured **Multi-Source Agentic RAG** system built with **LangGraph** and **Groq (`openai/gpt-oss-120b`)**. Instead of forcing every query through a static single-vector lookup, the agent autonomously plans and routes across five specialized tools—internal hybrid document search, live web search, Wikipedia, real-time stock market data, and deterministic AST-based math—while persisting multi-turn state in **SQLite** and tracing every execution step in **LangSmith**.

---

## Interface Preview

### Agentic Chat & Multi-Tool Execution Trace
![Multi-Source Agentic RAG Chat UI with Execution Trace](docs/assets/streamlit_chat_ui.png)

### 3-Stage RAGAS Evaluation Dashboard
![3-Stage RAGAS Evaluation Dashboard](docs/assets/streamlit_eval_dashboard.png)

### LangSmith Observability & Local Latency Telemetry
![LangSmith Remote Stats and SQLite Telemetry](docs/assets/streamlit_langsmith_telemetry.png)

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

## Evaluation Results (`similarity` vs `hybrid` vs `hybrid_rerank`)

The evaluation suite in [`data/eval/eval_dataset.json`](data/eval/eval_dataset.json) contains **8 golden QA pairs** grounded across **3 sample enterprise documents** (`13` indexed chunks in `data/documents/`).

Running [`scripts/run_evaluation.py`](scripts/run_evaluation.py) benchmarks all three retrieval stages sequentially and writes reproducible artifacts to [`reports/ragas_comparison.md`](reports/ragas_comparison.md) and [`reports/ragas_comparison.json`](reports/ragas_comparison.json).

### Live Measured Results (Groq `openai/gpt-oss-120b` + RAGAS v0.4.4 — 8 Golden QA Pairs)

| Stage | Context Precision | Context Recall | Faithfulness | Answer Relevancy | Source Hit@k | Term Recall | MRR | Avg Retrieval (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | 0.740 | 1.000 | 1.000 | **0.962** | 1.000 | 1.000 | 0.938 | 237.14 |
| `hybrid` | 0.750 | 1.000 | 1.000 | 0.953 | 1.000 | 1.000 | 0.938 | 288.15 |
| `hybrid_rerank` | **0.802** | **1.000** | **1.000** | 0.951 | 1.000 | 1.000 | **1.000** | 3617.27 |

- **Key observation**: Adding BM25 sparse retrieval + weighted RRF (`0.740 → 0.750`) and Cross-Encoder reranking (`0.750 → 0.802`) improved **RAGAS Context Precision by +8.4% relative (`0.740 → 0.802`)** and pushed **MRR to `1.000`**, while maintaining **Context Recall = `1.000`** and **Faithfulness = `1.000`** across all 8 questions.
- **Note on retrieval timing**: First-call lazy model initialization inside `hybrid_rerank` adds one-time load latency on CPU; steady-state retrieval + reranking runs in a fraction of that time, and you can also run `--retrieval-only` for fast offline diagnostics without LLM calls.

---

## LangSmith Observability & Telemetry

- **Remote Tracing**: Setting `LANGCHAIN_API_KEY` and `LANGCHAIN_TRACING_V2=true` in `.env` sends full LangGraph super-step, tool-call, and retriever traces to your LangSmith project (`multi-source-agentic-rag`). [`fetch_langsmith_stats()`](src/observability/langsmith_utils.py) queries LangSmith live (verified at **33 traced runs**, **`3.966s` P50 latency**, **`90.9%` success rate** across mixed evaluation and multi-tool agent runs).
- **Local SQLite Telemetry**: Every turn—whether LangSmith is enabled or running offline—is also logged to `data/checkpoints/telemetry.db` via `TelemetryTracker`, surfacing live `P50` / `P95` latency and tool-selection distributions directly inside the Streamlit dashboard.

---

## Key Engineering Decisions

| Component | Implementation | Rationale |
|---|---|---|
| **Agent Loop** | Cyclic `StateGraph` (`START → agent → tools → agent`) | Allows multi-step tool chaining (e.g., fetch financial metric → compute % share via `calculator` + live `stock_price`) before generating the final answer. |
| **LLM Backbone + Fallback** | `ChatGroq(model="openai/gpt-oss-120b")` + `GROQ_FALLBACK_MODEL=openai/gpt-oss-20b` | Fast tool-calling inference via Groq LPU hardware, with automatic fallback if the primary model hits free-tier daily token limits (`429`). |
| **Hybrid Fusion** | Weighted Reciprocal Rank Fusion (`k=60`, `0.55` dense / `0.45` sparse) | RRF is scale-invariant—unlike raw score averaging, it cleanly combines unbounded BM25 scores with bounded Chroma cosine similarities. |
| **Reranking Stage** | `cross-encoder/ms-marco-MiniLM-L-6-v2` on top-12 candidates → top-4 | Running cross-attention over 12 candidates instead of the whole corpus delivers strong ranking precision with bounded CPU overhead. |
| **Small-Corpus BM25 Guard** | Overlap fallback in `BM25Store.search` | Standard `BM25Okapi` IDF drops to `≤ 0` when a term appears in ≥50% of a tiny corpus; an overlap tie-breaker keeps exact keyword matching reliable at any scale. |
| **Math Safety** | Python `ast.parse(..., mode="eval")` whitelist | Evaluates arithmetic, powers, logs, and trig functions deterministically with zero `eval()` code-injection risk. |
| **Conversational Memory** | `langgraph-checkpoint-sqlite` (`SqliteSaver`) + `SessionStore` | Separates raw LangGraph graph state (`checkpoints`/`writes`) from lightweight UI thread metadata (title, timestamps, message count). |

---

## Repository Layout

```text
Multi-RAG/
├── app.py                              # Streamlit UI (Chat, Execution Traces, RAGAS & Telemetry Dashboard)
├── pyproject.toml                      # Project metadata & pytest configuration
├── requirements.txt                      # Minimum dependency versions
├── .env.example                        # Environment template (Groq, LangSmith, Tavily, retrieval params)
├── docs/
│   └── assets/                         # UI screenshots embedded in README
├── data/
│   ├── documents/                      # Sample enterprise corpus (RAG spec, Q4 financials, security SLA)
│   └── eval/
│       └── eval_dataset.json           # 8 golden QA pairs with ground-truth answers & expected sources
├── reports/
│   ├── ragas_comparison.json           # Machine-readable 3-stage evaluation results
│   └── ragas_comparison.md             # Markdown 3-stage comparison table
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

## Getting Started (Zero External DB Setup)

Everything—ChromaDB vectors (`data/chroma_db/`), BM25 sparse index, and SQLite memory/telemetry (`data/checkpoints/`)—runs embedded out of the box. No external Postgres, Redis, or Docker server is required.

### 1. Clone & Set Up Python 3.12+ Environment

```bash
git clone https://github.com/nivrutti1113/Multi-Source-Agentic-RAG-System.git
cd Multi-Source-Agentic-RAG-System

uv venv --python 3.12 .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

# Linux / macOS:
# source .venv/bin/activate

uv pip install -r requirements.txt
```

### 2. Configure API Keys (`.env`)

```bash
# Windows PowerShell:
Copy-Item .env.example .env

# Linux / macOS:
# cp .env.example .env
```

Open `.env` and add your keys (`GROQ_API_KEY` is free at [console.groq.com/keys](https://console.groq.com/keys)):

| Variable | Required | Purpose |
|---|---|---|
| `GROQ_API_KEY` | Yes (live chat & RAGAS judge) | Authenticates `openai/gpt-oss-120b` via Groq (with `openai/gpt-oss-20b` fallback) |
| `LANGCHAIN_API_KEY` | Optional | Enables LangSmith remote trace & latency analytics (free at [smith.langchain.com](https://smith.langchain.com)) |
| `TAVILY_API_KEY` | Optional | Uses Tavily for web search (falls back to free DuckDuckGo automatically if blank) |

### 3. Ingest the Knowledge Base

Index the 3 sample documents in `data/documents/` into ChromaDB and BM25:

```bash
python scripts/ingest.py
```

To use your own documents, drop `.pdf`, `.md`, `.txt`, or `.csv` files into `data/documents/` (or upload them directly in the Streamlit sidebar) and re-run ingestion.

---

## How to Run & Use

### Option A: Streamlit Web App (Recommended)

```bash
streamlit run app.py
```

Open the local URL printed in the terminal (usually `http://localhost:8501`):

1. **Chat Across Multiple Sources**: Ask a question in the **Agentic Chat** tab—the LangGraph agent automatically selects and chains the right tools.
2. **Inspect Execution Traces**: Expand `🔎 Execution Trace` under any reply to inspect which tools ran, arguments passed, retrieved document chunks, dense/RRF/cross-encoder scores, and latency.
3. **Upload Custom Documents**: Use the sidebar uploader (`PDF, MD, TXT, CSV`) and click **Save & Ingest Uploads** to query your own files immediately.
4. **Switch Retrieval Mode or Thread**: Toggle `hybrid_rerank` / `hybrid` / `similarity` or create/switch persistent SQLite threads from the sidebar (conversations survive restarts).
5. **View Benchmarks & Telemetry**: Switch to the **RAGAS Evaluation & LangSmith Telemetry** tab to run evaluations, view charts, and inspect P50/P95 latency.

#### Example Prompts to Try
- **Internal Docs + Math**: *"What was Aurora Cloud Corp's FY2025 total revenue, and what percentage came from AUR-RAG-PRO?"*
- **Docs + Live Stock + Math**: *"What was Aurora Cloud Corp's FY2025 revenue, what is NVDA's current stock price, and how many NVDA shares equal $10,000?"*
- **Wikipedia + Web Search**: *"Summarize Reciprocal Rank Fusion from Wikipedia and find recent benchmarks comparing BM25 + dense retrieval."*
- **Security Policy Lookup**: *"What is the SEV-1 incident acknowledgment SLA and SQLite retention policy?"*

### Option B: Interactive Terminal CLI

```bash
python scripts/cli.py --thread-id demo-session --mode hybrid_rerank
```

In-chat commands:
- `/mode <similarity|hybrid|hybrid_rerank>` — switch retrieval strategy live
- `/threads` — list all persisted SQLite conversation threads
- `/history` — print checkpointed messages for the current thread
- `/quit` — exit

### Running the 3-Stage Evaluation

```bash
# Full RAGAS evaluation (requires GROQ_API_KEY)
python scripts/run_evaluation.py

# Fast offline retrieval diagnostics (zero API calls)
python scripts/run_evaluation.py --retrieval-only
```

---

## Testing & Verification

```bash
pytest -v
```

All 15 unit and integration tests cover AST math safety, document chunking, BM25 persistence, 3-stage hybrid retrieval, SQLite thread persistence across fresh agent instances, P50/P95 telemetry aggregation, and 3-stage evaluation reporting.

---

## Tech Stack

- **Agent Orchestration**: `langgraph`, `langgraph-checkpoint-sqlite`, `langchain-core`
- **Inference**: `langchain-groq` (`openai/gpt-oss-120b`)
- **Retrieval & Reranking**: `chromadb`, `langchain-chroma`, `rank-bm25`, `sentence-transformers` (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`)
- **Tools**: `duckduckgo-search`, `tavily-python`, `wikipedia`, `yfinance`, Python `ast`
- **Evaluation & Observability**: `ragas`, `datasets`, `langsmith`
- **Interface & CLI**: `streamlit`, `rich`, `pydantic-settings`
