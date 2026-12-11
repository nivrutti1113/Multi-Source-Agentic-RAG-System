# Public Benchmark Evaluation — BEIR `scifact`

Generated at: `2026-12-11T10:41:35+00:00`

- **Corpus Size**: 600 real documents
- **Queries Evaluated**: 150
- **Similarity-Only Top-4 Misses**: 14 / 150
- **Recovered into Top-4 by Hybrid (BM25 + RRF)**: 6
- **Recovered into Top-4 by Hybrid + Cross-Encoder Rerank**: 3
- **Queries Promoted Higher by Reranker over Hybrid**: 7

| Stage | NDCG@10 | MRR@10 | Recall@10 | Hit@10 | Recall@4 | Hit@4 | Avg (ms) | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | 0.8706 | 0.8512 | 0.9400 | 0.9467 | 0.8973 | 0.9067 | 104.8 | 99.6 | 133.9 |
| `hybrid` | 0.8688 | 0.8442 | 0.9553 | 0.9600 | 0.8818 | 0.8933 | 126.9 | 121.1 | 160.4 |
| `hybrid_rerank` | 0.8048 | 0.7818 | 0.8998 | 0.9067 | 0.8418 | 0.8533 | 3426.6 | 2937.2 | 6329.3 |

## Sample Failure Cases Where `similarity` Failed and `hybrid` / `hybrid_rerank` Won

| Query ID | Query | Gold Doc(s) | Similarity Rank | Hybrid Rank | Hybrid+Rerank Rank |
|---|---|---|---:|---:|---:|
| `619` | Increased vessel density along with a reduction in fibrosis decreases the efficacy of chem | `20888849, 2565138` | 9 | 3 | **1** |
| `551` | ITAM phosphorylation prevents the transfer of the T cell receptor (TCR) signal from the ec | `33499189` | 5 | 5 | **3** |
| `716` | Low expression of miR7a exerts a biological function in testis. | `18421962` | 7 | 7 | **4** |
