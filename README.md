# Multi-Source Agentic RAG System

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Next.js 16](https://img.shields.io/badge/Frontend-Next.js%2016%20%2B%20Tailwind-000000.svg)](https://nextjs.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%2B%20SSE-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C.svg)](https://langchain-ai.github.io/langgraph/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20GPT--OSS%20120B-F55036.svg)](https://groq.com/)
[![ChromaDB](https://img.shields.io/badge/Vector%20Store-ChromaDB%20%2B%20BM25-FF6F00.svg)](https://www.trychroma.com/)
[![RAGAS](https://img.shields.io/badge/Evaluation-RAGAS-6E56CF.svg)](https://docs.ragas.io/)
[![LangSmith](https://img.shields.io/badge/Observability-LangSmith-10B981.svg)](https://smith.langchain.com/)

A full-stack, multi-tenant **Multi-Source Agentic RAG Platform** (**Aetheris Workbench**) built with **Next.js**, **FastAPI (SSE Streaming)**, **LangGraph**, and **Groq (`openai/gpt-oss-120b`)**. The agent autonomously routes across five specialized tools—tenant-isolated hybrid document search (`pdfplumber` table extraction + parent-child chunking + CRAG), live web search, Wikipedia, real-time stock market data, and AST-safe math—backed by **JWT Auth**, **SQLAlchemy** (SQLite/PostgreSQL), **LangGraph SQLite Checkpoints**, **RAGAS**, and **LangSmith**.

---

## Interface Preview

### Next.js 3-Pane Agentic Workbench & Live Trace Inspector
![Aetheris Next.js Multi-Source Agentic RAG Workbench](docs/assets/nextjs_workbench.png)

### 3-Stage RAGAS Evaluation & LangSmith Telemetry
![3-Stage RAGAS Evaluation Dashboard](docs/assets/streamlit_eval_dashboard.png)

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
        Dense & Sparse --> RRF[Balanced RRF Fusion\nk=60, 0.50 / 0.50]
        RRF --> Rerank[Cross-Encoder Reranker\nms-marco-MiniLM-L-6-v2]
    end

    AgentGraph -.->|Traces & Latency| LangSmith[LangSmith + Local telemetry.db]
```

---

## Corpus & Evaluation Results (`similarity` vs `hybrid` vs `hybrid_rerank`)

### 0. Real-World Knowledge Corpus (`297` Documents / `1,986` Chunks)

Built reproducibly via [`scripts/build_real_corpus.py`](scripts/build_real_corpus.py) and indexed with [`scripts/ingest.py`](scripts/ingest.py):

| Source Domain | Count | Contents |
|---|---:|---|
| **arXiv Preprints** (`data/documents/arxiv/`) | 120 | Real research abstracts & metadata across `cs.IR`, `cs.CL`, and `cs.LG` via arXiv Atom API |
| **SEC EDGAR Filings** (`data/documents/sec_filings/`) | 86 | Real `10-K`, `10-Q`, and `8-K` excerpts across 30 public companies (`AAPL`, `MSFT`, `NVDA`, `GOOGL`, `AMD`, `PLTR`, `JPM`, etc.) with real CIKs, EINs & accession numbers |
| **Public Technical & Standards Docs** (`data/documents/public_docs/`) | 87 | `15` IETF RFCs (`RFC 9110`, `7519`, `8446`, `6749`, etc.) + `72` Wikipedia technical, ML, systems, and finance articles |
| **Starter Enterprise Corpus** (`data/documents/`) | 4 | `aurora_q4_financial_report.md`, `rag_architecture_spec.md`, `security_and_compliance_policy.md`, `KITE_Robotics_Investor_Deck.pdf` |
| **Total Indexed Corpus** | **297** | **`1,986` chunks** indexed in ChromaDB (`BAAI/bge-small-en-v1.5`) + `BM25Okapi` |

---

### 1. Real-Corpus Benchmark (`297` Docs / `1,986` Chunks — [`data/eval/real_corpus_eval.json`](data/eval/real_corpus_eval.json))

Evaluated across `20` queries (`17` answerable across SEC EDGAR filings, arXiv preprints, and IETF RFCs + `3` adversarial traps) in [`reports/real_corpus/ragas_comparison.md`](reports/real_corpus/ragas_comparison.md):

| Stage | Samples | Source Hit@4 | Term Recall | MRR | Avg Retrieval (ms) |
|---|---:|---:|---:|---:|---:|
| `similarity` | 20 | 0.588 | 0.510 | 0.549 | 475.43 |
| `hybrid` | 20 | **0.941** (+35.3 pp) | **0.922** (+41.2 pp) | 0.681 | **245.91** |
| `hybrid_rerank` | 20 | 0.882 | 0.902 | **0.774** (+22.5 pp) | 5865.32 |

- **Why the gap is huge:** Boilerplate SEC headers (`"UNITED STATES SECURITIES AND EXCHANGE COMMISSION... Form 10-K"`) look almost identical in dense embedding space (`similarity` missed 7 of 8 SEC identifier queries), whereas BM25+RRF rescued recall to **`0.941`** and Cross-Encoder reranking pushed Rank-1 precision (**MRR**) to **`0.774`**.

---

### 2. Public IR Benchmarks — BEIR `SciFact` & BEIR `FiQA` ([`scripts/run_public_benchmark.py`](scripts/run_public_benchmark.py))

Evaluated on `600` real corpus documents and `150` test queries per benchmark (`rerank_candidate_k=16`, `adaptive_rerank=False`):

#### A. BEIR `SciFact` (Scientific Claim Verification — [`reports/public_benchmark_scifact.md`](reports/public_benchmark_scifact.md))

| Stage | NDCG@10 | MRR@10 | Recall@10 | Hit@10 | Hit@4 | Avg (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | **0.8706** | **0.8512** | 0.9400 | 0.9467 | **0.9067** | **104.8** | **133.9** |
| `hybrid` | 0.8688 | 0.8442 | **0.9553** | **0.9600** | 0.8933 | 126.9 | 160.4 |
| `hybrid_rerank` *(512-char clip)* | 0.8048 | 0.7818 | 0.8998 | 0.9067 | 0.8533 | 3426.6 | 6329.3 |

- `hybrid` improved `Recall@10` (`0.9400 → 0.9553`), `Hit@10` (`0.9467 → 0.9600`), and recovered **6 of 14** `similarity` top-4 misses.
- `hybrid_rerank` dropped when `rerank_max_chars=512` clipped long PubMed abstracts (explained in Failure Cases below).

#### B. BEIR `FiQA` (Financial Opinion QA — [`reports/public_benchmark_fiqa.md`](reports/public_benchmark_fiqa.md), `rerank_max_chars=1500`)

| Stage | NDCG@10 | MRR@10 | Recall@10 | Hit@10 | Hit@4 | Avg (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | **0.7983** | **0.8572** | **0.8544** | **0.9533** | **0.9067** | **201.8** | **273.6** |
| `hybrid` | 0.7227 | 0.7701 | 0.8126 | 0.9333 | 0.8467 | 225.0 | 299.7 |
| `hybrid_rerank` | 0.7570 | 0.8251 | 0.7944 | 0.9133 | 0.8733 | 9906.3 | 15974.9 |

- On conversational forum QA (`FiQA`), noisy lexical overlap pulled `hybrid` down, while `hybrid_rerank` recovered **+5.5 pp MRR** over `hybrid` (`0.7701 → 0.8251`) and rescued queries with typos or phrasing mismatches where `similarity` missed top-4.

---

### 3. 60-Question Core Suite: 3-Doc Baseline vs 297-Doc Distractor Stress Test

Running the exact same [`data/eval/eval_dataset.json`](data/eval/eval_dataset.json) (`45` answerable + `15` adversarial traps) inside the **297-document** index ([`reports/benchmark_60q_expanded/ragas_comparison.md`](reports/benchmark_60q_expanded/ragas_comparison.md)) exposes dense retrieval degradation under real distractors:

| Stage | Corpus Scope | Source Hit@4 | Term Recall | MRR | Avg Retrieval (ms) |
|---|---|---:|---:|---:|---:|
| `similarity` | 3 docs (baseline) | 1.000 | 0.978 | 0.961 | 99.09 |
| `similarity` | **297 docs (+293 distractors)** | 0.978 | **0.659** | 0.928 | 643.68 |
| `hybrid` | **297 docs (+293 distractors)** | 0.956 | **0.789** (+13.0 pp) | 0.944 | **521.43** |
| `hybrid_rerank` | **297 docs (+293 distractors)** | 0.956 | **0.822** (+16.3 pp) | **0.956** | 6929.49 |

### 4. Live Measured RAGAS Results (Groq `openai/gpt-oss-120b` + RAGAS v0.4.4 — 8 Core QA Pairs, [`reports/ragas_comparison.md`](reports/ragas_comparison.md))

| Stage | Context Precision | Context Recall | Faithfulness | Answer Relevancy | Source Hit@k | Term Recall | MRR | Avg Retrieval (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | 0.740 | 1.000 | 1.000 | **0.962** | 1.000 | 1.000 | 0.938 | 237.14 |
| `hybrid` | 0.750 | 1.000 | 1.000 | 0.953 | 1.000 | 1.000 | 0.938 | 288.15 |
| `hybrid_rerank` | **0.802** | **1.000** | **1.000** | 0.951 | 1.000 | 1.000 | **1.000** | 3617.27 |

- **End-to-End Groq LLM Abstention Accuracy (`15/15` adversarial traps in [`reports/benchmark_60q.md`](reports/benchmark_60q.md)):** **`1.000` (100%)** refusal on out-of-scope / false-premise questions without hallucination.

---

## Failure Cases & When Hybrid + Reranking Matters

Instead of assuming hybrid + rerank always wins, we logged exact query-level successes and failure modes across our benchmarks:

### A. Where Similarity-Only Failed and Hybrid / Rerank Won

| Dataset / Query ID | Query | Similarity (Dense-Only) | Hybrid (BM25 + RRF) | Hybrid + Rerank | Why It Happened |
|---|---|---|---|---|---|
| `real_corpus` / `rc-02` | *SEC filing with Accession `0000320193-26-000026` and EIN `94-2404110`* | **Miss** (`INTC`, `SNOW`, `NOW`, `V`) | **Rank #2** (`sec_AAPL_10-K`) | **Rank #1** (`sec_AAPL_10-K`) | Dense embeddings collapse SEC Form 10-K boilerplate headers; BM25 isolates the rare accession/EIN tokens and Cross-Encoder promotes Apple 10-K to #1. |
| `real_corpus` / `rc-04` | *SEC CIK & address for `001-07882` and EIN `94-1692300`* | **Miss** (`INTC`, `NOW`, `JPM`, `IBM`) | **Rank #2** (`sec_AMD_10-K`) | **Rank #1** (`sec_AMD_10-K`) | Same dense boilerplate collision across 86 filings; hybrid + rerank nails AMD's 10-K at #1. |
| `real_corpus` / `rc-03` | *Filing for Commission File Number `001-39540` and EIN `68-0551851`* | **Miss** (`GOOGL`, `INTC`, `MA`) | **Miss** (`PLTR 8-K/10-Q`) | **Rank #3** (`sec_PLTR_10-K`) | Hybrid found Palantir (`8-K`, `10-Q`), and Cross-Encoder pulled the `10-K` into top-4. |
| `real_corpus` / `rc-15` | *What is STD 97 and which HTTP RFCs (7231, 7538) does it obsolete?* | **Rank #3** (`RFC 9113` & `9112` beat `9110`) | **Rank #2** (`RFC 9110`) | **Rank #1** (`RFC 9110`) | Dense search conflated HTTP/2 & HTTP/1.1 RFCs; reranker matched exact obsolescence clause. |
| `benchmark_60q` / `eval-07` | *What chunk size, overlap, candidate k, and final reranked k are configured?* | **Rank #4** (3 arXiv RAG papers in slots 1–3; `Term Recall=0.0`) | **Rank #2** (`rag_architecture_spec.md`) | **Rank #1** (`rag_architecture_spec.md`) | 120 arXiv IR papers flooded dense top-3 with generic RAG chunking prose. |
| `BEIR SciFact` / `619` | *Increased vessel density along with a reduction in fibrosis...* | **Rank #9** (Missed top-4) | **Rank #3** | **Rank #1** | Lexical overlap on specialized biomedical terms lifted recall; Cross-Encoder promoted to #1. |
| `BEIR FiQA` / `9771` | *Is there any emprical research done on 'adding to a loser'* | **Rank #9** (Missed top-4) | **Rank #7** | **Rank #1** | Real-world typo (`emprical`) hurt dense similarity; Cross-Encoder recognized `"adding to a loser"` relevance and ranked gold passage #1. |

### B. Engineering Bug Caught via Failure Analysis: RRF Weight Lockout

During our initial 297-doc run, `DENSE_WEIGHT=0.55` / `SPARSE_WEIGHT=0.45` with `RRF_K=60` produced an unexpected failure: `hybrid` scored the exact same `0.588` Hit@4 as `similarity`! Checking the RRF math revealed why:
- Sparse rank #1 (when missing from dense top-12) scored `0.45 / (60 + 1) = 0.00738`
- Dense rank #12 (with zero BM25 match) scored `0.55 / (60 + 12) = 0.00764 > 0.00738`

A `0.55 / 0.45` split mathematically locked **sparse rank #1 behind dense rank #12**, and `rerank_candidate_k=6` dropped sparse-only matches before reranking. Balancing RRF to `0.50 / 0.50` and raising `rerank_candidate_k=10` immediately lifted `hybrid` Source Hit@4 from **`0.588` → `0.941`** (+35.3 pp).

### C. Honest Failure Cases Where Hybrid / Reranking Still Struggles

1. **Passage Truncation in Cross-Encoder (`BEIR SciFact`):** With `rerank_max_chars=512`, long PubMed abstracts (~1,500–2,000 chars) are clipped before the Results/Conclusion sentences, causing `hybrid_rerank` (`0.8048` NDCG@10) to underperform `similarity` (`0.8706`) and `hybrid` (`0.8688`).
2. **Conversational Vocabulary Mismatch (`BEIR FiQA`):** Informal forum queries (e.g., asking about `"minimizing taxes"` vs passages discussing `"cost-basis harvesting"`) introduce noisy BM25 matches at `0.50` sparse weight, dropping `hybrid` NDCG@10 (`0.7983 → 0.7227`).
3. **Intra-Company SEC Form Collisions (`real_corpus` / `rc-01`):** For NVIDIA (`0-23985`, `94-3177549`), `sec_NVDA_10-K`, `sec_NVDA_10-Q`, and `sec_NVDA_8-K` all share identical identifiers; `hybrid_rerank` ranked `sec_NVDA_10-Q` #1 and `sec_NVDA_8-K` #2, pushing `10-K` outside top-4 without explicit metadata filtering on `form_type`.
4. **Generic Observability Terms (`eval-19`):** Adding Wikipedia/arXiv LangChain docs diluted BM25 scores for `"LangSmith"` and `"observability"`, causing `hybrid` to miss `security_and_compliance_policy.md` where `similarity` caught it at #2.

---

## Limitations & Engineering Tradeoffs

1. **Corpus Scale & In-Memory Sparse Index (`297` docs / `1,986` chunks):** While far stronger than the initial 3-doc toy corpus, `297` documents is still a single-node local benchmark rather than a multi-million-document enterprise index. `BM25Store` serializes all chunks to `bm25_index.json` and holds the `BM25Okapi` matrix in RAM; scaling beyond ~50k–100k chunks requires replacing JSON BM25 with OpenSearch/Elasticsearch, PostgreSQL `tsvector`, or Qdrant native sparse vectors.
2. **External Groq API Dependency & Rate Limits:** Live agent orchestration and RAGAS LLM-as-a-judge evaluation depend on Groq (`openai/gpt-oss-120b` with `20b` fallback). Free-tier TPM/RPM ceilings require aggressive conversation windowing (`12,000` chars / 6 turns), introduce external network/availability coupling, and do not run fully air-gapped without swapping `ChatGroq` for Ollama/vLLM.
3. **CPU Cross-Encoder Latency (`1.3s – 9.9s`):** Running `cross-encoder/ms-marco-MiniLM-L-6-v2` on CPU is the primary latency bottleneck (`~3.4s` on SciFact with 512-char clips, `~5.9s` on the 297-doc corpus, `~9.9s` on FiQA with 1,500-char passages and `rerank_candidate_k=16`, vs `~105–640 ms` for dense/hybrid). Production SLAs require GPU/ONNX/TensorRT serving or a hosted reranker API—and tuning `rerank_max_chars` carefully to balance latency vs truncation loss.
4. **Fixed Character Chunking & Single-Hop CRAG:** Character-level recursive splitting (`800` / `1600` parent-child) can still break wide SEC financial tables across chunks, single-pass CRAG keyword rewriting cannot decompose true multi-hop questions across separate filings, and MS MARCO MiniLM is a general web-QA reranker rather than a domain-adapted biomedical or financial reranker.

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
| **Hybrid Fusion** | Balanced Reciprocal Rank Fusion (`k=60`, `0.50` dense / `0.50` sparse) | RRF is scale-invariant and balanced `0.50/0.50` prevents dense rank-12 hits (`0.55/72`) from locking out sparse rank-1 exact matches (`0.45/61`). |
| **Reranking Stage** | `cross-encoder/ms-marco-MiniLM-L-6-v2` on top-10 candidates → top-4 | Scoring top-10 RRF candidates (up to 800 chars) preserves sparse exact-identifier candidates for cross-attention reranking while bounding CPU overhead. |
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
│   ├── documents/                      # 297 real docs: arxiv/ (120), sec_filings/ (86), public_docs/ (87) + 4 starter docs
│   └── eval/
│       ├── eval_dataset.json           # 60 core QA + adversarial trap pairs
│       └── real_corpus_eval.json       # 20 SEC / arXiv / IETF RFC exact-ID & semantic eval pairs
├── reports/
│   ├── public_benchmark_scifact.md     # BEIR SciFact 3-stage IR metrics & failure cases
│   ├── public_benchmark_fiqa.md        # BEIR FiQA 3-stage IR metrics & failure cases
│   ├── real_corpus/                    # 297-doc real corpus benchmark output
│   ├── benchmark_60q_expanded/         # 60-question benchmark across 297-doc distractor index
│   ├── ragas_comparison.json           # Machine-readable live Groq RAGAS results
│   └── ragas_comparison.md             # Markdown 3-stage RAGAS comparison table
├── scripts/
│   ├── build_real_corpus.py            # Fetches 120 arXiv + 86 SEC EDGAR + 87 public docs
│   ├── cli.py                          # Interactive Rich terminal chatbot with thread switching
│   ├── ingest.py                       # Document loader, chunker & dual ChromaDB/BM25 indexer
│   ├── run_evaluation.py               # 3-stage RAGAS & retrieval diagnostic runner
│   └── run_public_benchmark.py         # Public BEIR benchmark runner (SciFact / FiQA / NFCorpus)
├── src/
│   ├── config.py                       # Pydantic Settings & LangSmith env bootstrap
│   ├── agent/
│   │   ├── graph.py                    # MultiSourceAgenticRAG orchestration & trace capture
│   │   ├── prompts.py                  # Tool-selection system instructions
│   │   └── state.py                    # AgentState (MessagesState + retrieval_mode)
│   ├── evaluation/
│   │   ├── public_benchmark.py         # BEIR loader, NDCG/MRR/Recall metrics & failure analyzer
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
└── tests/                              # 27 unit & real integration tests (mocked CI-safe + live local HF/FastAPI)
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

Index the **297** documents (`1,986` chunks across arXiv, SEC EDGAR, IETF RFCs, Wikipedia, and starter docs) in `data/documents/` into ChromaDB and BM25:

```bash
python scripts/ingest.py
```

To use your own documents, drop `.pdf`, `.md`, `.txt`, or `.csv` files into `data/documents/` (or upload them directly in the Streamlit sidebar) and re-run ingestion.

---

## How to Run & Use

### Option A: Full-Stack Production Workbench (FastAPI + Next.js — Recommended)

Start the FastAPI backend (`http://127.0.0.1:8000`) and Next.js frontend (`http://localhost:3000`):

```bash
# Terminal 1 — FastAPI REST & SSE Backend
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Next.js Frontend Workbench
cd frontend
npm install
npm run build && npm run start
```

Open **http://localhost:3000** (opens directly into an isolated per-browser Gray & Ink Black Workbench — no login required, with chats and uploaded documents scoped strictly per browser via `X-Workspace-ID`):
1. **Agentic Workbench**: Ask questions across your private workspace docs, web, Wikipedia, stock quotes, and math—responses stream live over SSE with real-time tool steps and a **Trace Inspector** drawer showing every retrieved chunk's `dense`, `bm25`, `rrf`, and `rerank` scores.
2. **Knowledge Base**: Drag-and-drop `.pdf`, `.md`, `.txt`, or `.csv` files (parsed with `pdfplumber` table extraction + parent-child chunking in background jobs, isolated per browser workspace; click **Load Sample Docs** to optionally seed the 3 enterprise sample files).
3. **RAGAS & Telemetry**: View P50/P95 latency, tool/model usage, and 3-stage RAGAS benchmark comparisons.

### Option B: Docker Compose (FastAPI + Next.js + PostgreSQL + Redis)

```bash
docker compose up --build
```

### Option C: Lightweight Streamlit UI or Terminal CLI

```bash
# Single-user Streamlit UI (http://localhost:8501)
streamlit run app.py

# Interactive Rich Terminal CLI
python scripts/cli.py --thread-id demo-session --mode hybrid_rerank
```

#### Example Prompts to Try
- **Internal Docs + Math**: *"What was Aurora Cloud Corp's FY2025 total revenue, and what percentage came from AUR-RAG-PRO?"*
- **Docs + Live Stock + Math**: *"Check NVDA's current stock price and calculate how many NVDA shares equal 10% of Aurora Cloud Corp's FY2025 revenue ($41.28M)."*
- **Wikipedia + Web Search**: *"Summarize Reciprocal Rank Fusion from Wikipedia and find recent benchmarks comparing BM25 + dense retrieval."*
- **Security Policy Lookup**: *"What is the SEV-1 incident acknowledgment SLA and SQLite retention policy?"*
- **SEC Filing & Exact ID Lookup**: *"Find the SEC Form 10-K with Accession Number 0000320193-26-000026 and IRS EIN 94-2404110."*
- **arXiv & RFC Lookup**: *"Summarize SmartGridBench (arXiv:2612.00963v1) and check which HTTP RFCs STD 97 (RFC 9110) obsoletes."*

### Running the 3-Stage & Public BEIR Evaluations

```bash
# Optional: fetch/refresh the 293-doc real corpus (arXiv, SEC EDGAR, IETF RFCs, Wikipedia)
python scripts/build_real_corpus.py
python scripts/ingest.py

# Public BEIR benchmarks (NDCG@10, MRR@10, Recall@10, Hit@4 + failure analysis)
python scripts/run_public_benchmark.py --dataset scifact --max-queries 150 --max-corpus 600 --rerank-candidate-k 16
python scripts/run_public_benchmark.py --dataset fiqa --max-queries 150 --max-corpus 600 --rerank-candidate-k 16 --rerank-max-chars 1500

# Full RAGAS evaluation (requires GROQ_API_KEY)
python scripts/run_evaluation.py

# Fast offline retrieval diagnostics (zero API calls)
python scripts/run_evaluation.py --retrieval-only
```

---

## Testing & Verification

```bash
pytest -v
cd frontend && npm run lint && npm run build
```

All **27** backend unit and real integration tests cover:
- **Real Retrieval Integration (`tests/test_retrieval_integration.py`)**: Live `BAAI/bge-small-en-v1.5` + `BM25Okapi` + `cross-encoder/ms-marco-MiniLM-L-6-v2` verification of exact-ID recovery over dense distractors, parent-child `document_search` expansion, `pdfplumber` PDF ingestion, CRAG query rewrite fallback, and multi-tenant `delete_source` isolation.
- **Real FastAPI Integration (`tests/test_api_integration.py` & `tests/test_api.py`)**: Full HTTP lifecycle with SQLAlchemy + `TestClient`, JWT registration/conflict/login/401 validation, `.csv`/`.md` background ingestion + cleanup, prompt-injection & PII redaction guardrails, per-tenant RPM rate limits (`429`), monthly query quota enforcement (`402`), SSE streaming, billing upgrades, and `/api/evaluation/run`.
- **Unit & Persistence Tests**: AST math safety, BM25 JSON persistence, LangGraph SQLite/SQLAlchemy checkpointing, telemetry P50/P95 aggregation, and BEIR IR metrics + failure-case analysis.

---

## Tech Stack

- **Agent Orchestration**: `langgraph`, `langgraph-checkpoint-sqlite`, `langchain-core`
- **Inference**: `langchain-groq` (`openai/gpt-oss-120b`)
- **Retrieval & Reranking**: `chromadb`, `langchain-chroma`, `rank-bm25`, `sentence-transformers` (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`)
- **Tools**: `duckduckgo-search`, `tavily-python`, `wikipedia`, `yfinance`, Python `ast`
- **Evaluation & Observability**: `ragas`, `datasets`, `langsmith`
- **Interface & CLI**: `streamlit`, `rich`, `pydantic-settings`
