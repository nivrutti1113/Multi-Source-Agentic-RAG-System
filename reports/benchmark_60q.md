# 60-Question Adversarial, Abstention & Latency Benchmark

Generated at: 2026-12-07T07:31:45+00:00

- **Dataset:** 60 questions (45 answerable across exact_numeric, semantic_paraphrase, multi_hop + 15 dversarial_unanswerable traps)
- **CPU Rerank Latency Optimization (hybrid_rerank, uncached):** 3422.50 ms -> **1327.89 ms** (**-61.2% / 2.58x faster**)
- **End-to-End Groq LLM Abstention Accuracy (15/15 adversarial traps):** **1.000 (100%)**

| Stage | Samples | Source Hit@k | Term Recall | MRR | Retrieval Abstention Gate | Avg Retrieval (ms) |
|---|---:|---:|---:|---:|---:|---:|
| similarity | 60 | 1.000 | 0.978 | 0.961 | 0.000 | 99.09 |
| hybrid | 60 | 1.000 | 1.000 | 0.967 | 0.000 | 96.78 |
| hybrid_rerank | 60 | 1.000 | 1.000 | 0.989 | 0.133 | 1327.89 |
