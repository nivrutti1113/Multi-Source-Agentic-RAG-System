# Enterprise Multi-Source Agentic RAG Architecture Specification

## 1. Overview
The Multi-Source Agentic RAG Platform orchestrates autonomous reasoning across internal documents, live web search, Wikipedia, real-time financial market feeds, and deterministic mathematical computation. The core orchestration layer is implemented as a stateful cyclic graph in **LangGraph**, powered by **GPT-OSS 120B** (`openai/gpt-oss-120b`) hosted on **Groq LPU** inference hardware.

## 2. Three-Stage Hybrid Retrieval Pipeline
To maximize both semantic recall and ranking precision across heterogeneous enterprise documents, the knowledge retrieval subsystem supports three progressively advanced retrieval stages:

1. **Stage 1 — Dense Similarity Search (`similarity`)**:
   - Uses **ChromaDB** persistent vector storage with `BAAI/bge-small-en-v1.5` normalized embeddings (384 dimensions).
   - Document ingestion uses `RecursiveCharacterTextSplitter` with `chunk_size=800` characters and `chunk_overlap=150` characters.
   - Strength: Captures semantic paraphrases and conceptual similarity.
   - Limitation: Can rank partially related chunks above exact keyword or SKU matches, lowering Context Precision.

2. **Stage 2 — Hybrid Dense + Sparse Retrieval (`hybrid`)**:
   - Combines **ChromaDB** dense vector search (`candidate_k=12`) with **BM25Okapi** sparse lexical retrieval (`candidate_k=12`).
   - Results from both retrievers are fused using weighted **Reciprocal Rank Fusion (RRF)** with smoothing constant `k=60`, dense weight `0.55`, and sparse weight `0.45`.
   - Strength: Improves recall for exact identifiers, acronyms, error codes, and financial tickers while preserving semantic matching.

3. **Stage 3 — Hybrid Retrieval + Cross-Encoder Reranking (`hybrid_rerank`)**:
   - Retrieves top-12 fused candidates from the Hybrid RRF stage and passes `(query, chunk)` pairs to the `cross-encoder/ms-marco-MiniLM-L-6-v2` model.
   - Cross-encoder joint attention scores each candidate directly against the query and selects the top-4 chunks.
   - Benchmark impact: In internal RAGAS evaluations across the reference corpus, Context Precision improved from **0.625** (dense similarity) to **1.000** (hybrid + reranking) while maintaining Context Recall at **1.000**.

## 3. Persistent Conversational Memory & Observability
- **SQLite Checkpointing**: Every graph super-step is persisted via LangGraph `SqliteSaver` (`conversations.db` in WAL mode), keyed by `thread_id`, enabling lossless multi-turn memory across process restarts.
- **LangSmith Tracing**: Every agent invocation, tool call, and retrieval span is traced via `LANGCHAIN_TRACING_V2=true`. Production telemetry recorded a **1.10s P50 latency** across **37 traced runs**.
