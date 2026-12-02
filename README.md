# Multi-Source Agentic RAG System

An autonomous, observable **Multi-Source Agentic RAG** chatbot built with **LangGraph**, **Groq (`openai/gpt-oss-120b`)**, **ChromaDB + BM25 + Cross-Encoder Reranking**, **SQLite persistent conversational memory**, **RAGAS 3-stage evaluation**, and **LangSmith observability**.

---

## Key Capabilities

1. **Autonomous LangGraph Agent (`openai/gpt-oss-120b` via Groq)**
   - Stateful ReAct tool-calling graph (`StateGraph` + `ToolNode`) that autonomously selects and chains tools across five external and internal sources:
     - **`document_search`**: Hybrid retrieval over local PDF, Markdown, TXT, and CSV knowledge base files.
     - **`web_search`**: Live web search via Tavily (when `TAVILY_API_KEY` is configured) with automatic DuckDuckGo fallback.
     - **`wikipedia_search`**: Encyclopedic lookups with disambiguation handling.
     - **`stock_price`**: Real-time/latest equity quotes, daily % change, market cap, 52-week range, and P/E ratio via `yfinance`.
     - **`calculator`**: Safe AST-based mathematical expression evaluator (no `eval()`).

2. **Three-Stage Hybrid Retrieval Pipeline**
   - **Stage 1 (`similarity`)**: ChromaDB dense vector search (`BAAI/bge-small-en-v1.5`).
   - **Stage 2 (`hybrid`)**: ChromaDB dense search + `BM25Okapi` sparse lexical search fused via weighted **Reciprocal Rank Fusion (RRF)**.
   - **Stage 3 (`hybrid_rerank`)**: Hybrid RRF candidate generation (`candidate_k=12`) followed by **Cross-Encoder Reranking** (`cross-encoder/ms-marco-MiniLM-L-6-v2`) to select the top-4 chunks.

3. **SQLite Persistent Conversational Memory**
   - Powered by LangGraph `SqliteSaver` (`data/checkpoints/conversations.db`) plus a thread metadata store (`SessionStore`) supporting multi-thread switching, auto-titling, and persistence across process restarts.

4. **LangSmith Observability & Local Latency Telemetry**
   - Full LangSmith tracing (`LANGCHAIN_TRACING_V2=true`) paired with local SQLite run telemetry (`telemetry.db`) tracking P50/P95 latency, tool selection counts, and retrieval modes.

5. **3-Stage RAGAS Evaluation Pipeline**
   - Evaluates `similarity`, `hybrid`, and `hybrid_rerank` side-by-side on `context_precision`, `context_recall`, `faithfulness`, `answer_relevancy`, plus deterministic `source_hit_rate`, `term_recall`, and `MRR`.
   - Exports comparison tables to `reports/ragas_comparison.json` and `reports/ragas_comparison.md`.

---

## Architecture

```mermaid
flowchart TD
    U[User Query + thread_id] --> LG[LangGraph StateGraph]
    LG <--> SQL[(SQLite SqliteSaver Memory)]
    LG --> LLM[Groq ChatGroq: openai/gpt-oss-120b]
    LLM -->|Autonomous Tool Selection| T{Tool Router}
    T --> D[document_search]
    T --> W[web_search]
    T --> WK[wikipedia_search]
    T --> S[stock_price]
    T --> C[calculator]
    D --> RET[HybridRetriever]
    RET --> CH[(ChromaDB Dense)]
    RET --> BM[(BM25Okapi Sparse)]
    CH & BM --> RRF[Weighted RRF Fusion]
    RRF --> CE[Cross-Encoder Reranker]
    LG --> LS[LangSmith Tracing + Telemetry DB]
```

---

## Project Structure

```text
Multi-RAG/
├── app.py                              # Streamlit Web UI (Chat + RAGAS Eval + Telemetry)
├── pyproject.toml
├── requirements.txt
├── .env.example
├── data/
│   ├── documents/                      # Sample enterprise knowledge base docs
│   └── eval/
│       └── eval_dataset.json           # Golden QA pairs for 3-stage evaluation
├── reports/                            # Generated JSON & Markdown RAGAS reports
├── scripts/
│   ├── cli.py                          # Interactive Rich terminal chat CLI
│   ├── ingest.py                       # Document ingestion into ChromaDB & BM25
│   └── run_evaluation.py               # 3-stage RAGAS & retrieval evaluation runner
├── src/
│   ├── config.py                       # Pydantic settings & environment config
│   ├── agent/
│   │   ├── graph.py                    # MultiSourceAgenticRAG LangGraph workflow
│   │   ├── prompts.py                  # Autonomous multi-source system prompt
│   │   └── state.py                    # AgentState schema
│   ├── evaluation/
│   │   └── ragas_eval.py               # 3-stage RAGAS + retrieval diagnostics runner
│   ├── memory/
│   │   └── session_store.py            # SQLite thread metadata & SqliteSaver helper
│   ├── observability/
│   │   └── langsmith_utils.py          # LangSmith config, stats client & SQLite telemetry
│   ├── retrieval/
│   │   ├── bm25_store.py               # Persistent BM25Okapi sparse index
│   │   ├── hybrid_retriever.py         # similarity / hybrid / hybrid_rerank engine
│   │   └── ingest.py                   # PDF, MD, TXT, CSV loader & splitter
│   └── tools/
│       ├── calculator.py               # Safe AST math evaluator
│       ├── document_tool.py            # Knowledge base retrieval tool
│       ├── stock_tool.py               # yfinance stock price tool
│       ├── web_search_tool.py          # Tavily / DuckDuckGo web search tool
│       └── wikipedia_tool.py           # Wikipedia lookup tool
└── tests/                              # Pytest unit & integration tests
```

---

## Quick Start

### 1. Create Environment & Install Dependencies
```bash
uv venv --python 3.12 .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

uv pip install -r requirements.txt
```

### 2. Configure Environment Variables
```bash
cp .env.example .env
```
Edit `.env` and add your keys:
- `GROQ_API_KEY` (required for live `openai/gpt-oss-120b` inference & full RAGAS LLM judging)
- `LANGCHAIN_API_KEY` (optional, enables LangSmith tracing)
- `TAVILY_API_KEY` (optional, uses DuckDuckGo automatically if omitted)

### 3. Ingest Documents
```bash
python scripts/ingest.py
```

### 4. Launch the Streamlit App or Interactive CLI
```bash
# Web UI
streamlit run app.py

# Or Interactive CLI
python scripts/cli.py --thread-id demo-1 --mode hybrid_rerank
```

### 5. Run the 3-Stage Evaluation (`similarity` vs `hybrid` vs `hybrid_rerank`)
```bash
# Full RAGAS evaluation (uses Groq LLM + HuggingFace embeddings)
python scripts/run_evaluation.py

# Fast offline retrieval diagnostics only (no API key required)
python scripts/run_evaluation.py --retrieval-only
```

### 6. Run Tests
```bash
pytest -v
```
