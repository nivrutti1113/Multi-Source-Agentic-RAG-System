# Public Benchmark Evaluation — BEIR `fiqa`

Generated at: `2026-12-11T16:32:19+00:00`

- **Corpus Size**: 600 real documents
- **Queries Evaluated**: 150
- **Similarity-Only Top-4 Misses**: 14 / 150
- **Recovered into Top-4 by Hybrid (BM25 + RRF)**: 3
- **Recovered into Top-4 by Hybrid + Cross-Encoder Rerank**: 3
- **Queries Promoted Higher by Reranker over Hybrid**: 9

| Stage | NDCG@10 | MRR@10 | Recall@10 | Hit@10 | Recall@4 | Hit@4 | Avg (ms) | P50 (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `similarity` | 0.7983 | 0.8572 | 0.8544 | 0.9533 | 0.7179 | 0.9067 | 201.8 | 195.6 | 273.6 |
| `hybrid` | 0.7227 | 0.7701 | 0.8126 | 0.9333 | 0.6485 | 0.8467 | 225.0 | 210.0 | 299.7 |
| `hybrid_rerank` | 0.7570 | 0.8251 | 0.7944 | 0.9133 | 0.6826 | 0.8733 | 9906.3 | 8829.4 | 15974.9 |

## Sample Failure Cases Where `similarity` Failed and `hybrid` / `hybrid_rerank` Won

| Query ID | Query | Gold Doc(s) | Similarity Rank | Hybrid Rank | Hybrid+Rerank Rank |
|---|---|---|---:|---:|---:|
| `9771` | Is there any emprical research done on 'adding to a loser' | `263955, 28740` | 9 | 7 | **1** |
| `988` | Where should I invest my savings? | `107688, 226053` | 6 | 4 | **1** |
| `2895` | Where should a young student put their money? | `328691, 521996` | 5 | 2 | **4** |
