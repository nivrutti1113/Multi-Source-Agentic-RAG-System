"""Public IR benchmark evaluation (BEIR SciFact / FiQA / NFCorpus) for similarity vs hybrid vs hybrid_rerank."""

from __future__ import annotations

import csv
import json
import math
import random
import statistics
import time
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from langchain_core.documents import Document

from src.config import PROJECT_ROOT, RetrievalMode, Settings
from src.retrieval.hybrid_retriever import HybridRetriever

BEIR_BASE_URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets"


@dataclass(slots=True)
class PublicBenchmarkSample:
    """Single query with ground-truth relevance judgments."""

    query_id: str
    query: str
    relevant_docs: dict[str, int]


@dataclass(slots=True)
class PublicBenchmarkStageResult:
    """Aggregated IR metrics for one retrieval mode on a public benchmark."""

    dataset: str
    mode: RetrievalMode
    corpus_size: int
    num_queries: int
    ndcg_at_10: float
    mrr_at_10: float
    recall_at_10: float
    hit_at_10: float
    recall_at_4: float
    hit_at_4: float
    avg_ms: float
    p50_ms: float
    p95_ms: float
    per_query: list[dict[str, Any]] = field(default_factory=list)


def _dcg(rels: list[int], k: int) -> float:
    score = 0.0
    for idx, rel in enumerate(rels[:k], start=1):
        if rel > 0:
            score += (2**rel - 1) / math.log2(idx + 1)
    return score


def compute_ir_metrics(
    ranked_doc_ids: list[str],
    relevant_docs: dict[str, int],
) -> dict[str, float]:
    """Compute NDCG@10, MRR@10, Recall@10, Hit@10, Recall@4, and Hit@4 for one query."""
    if not relevant_docs:
        return {
            "ndcg@10": 0.0,
            "mrr@10": 0.0,
            "recall@10": 0.0,
            "hit@10": 0.0,
            "recall@4": 0.0,
            "hit@4": 0.0,
            "first_relevant_rank": 0.0,
        }

    # Deduplicate doc_ids preserving rank order (in case a doc has multiple chunks)
    seen: set[str] = set()
    unique_ranked: list[str] = []
    for did in ranked_doc_ids:
        if did not in seen:
            seen.add(did)
            unique_ranked.append(did)

    rels_10 = [relevant_docs.get(did, 0) for did in unique_ranked[:10]]
    ideal_rels = sorted(relevant_docs.values(), reverse=True)
    idcg = _dcg(ideal_rels, 10)
    ndcg_10 = (_dcg(rels_10, 10) / idcg) if idcg > 0 else 0.0

    mrr_10 = 0.0
    first_rank = 0
    for rank, did in enumerate(unique_ranked[:10], start=1):
        if relevant_docs.get(did, 0) > 0:
            mrr_10 = 1.0 / rank
            first_rank = rank
            break

    rel_set = {did for did, r in relevant_docs.items() if r > 0}
    hits_10 = len(rel_set.intersection(unique_ranked[:10]))
    hits_4 = len(rel_set.intersection(unique_ranked[:4]))

    return {
        "ndcg@10": ndcg_10,
        "mrr@10": mrr_10,
        "recall@10": hits_10 / len(rel_set),
        "hit@10": 1.0 if hits_10 > 0 else 0.0,
        "recall@4": hits_4 / len(rel_set),
        "hit@4": 1.0 if hits_4 > 0 else 0.0,
        "first_relevant_rank": float(first_rank),
    }


def _download_beir_from_hf(dataset_name: str, ds_dir: Path) -> bool:
    """Download BEIR corpus/queries parquet and qrels TSV from HuggingFace BeIR/* mirrors."""
    import pandas as pd

    qrels_dir = ds_dir / "qrels"
    ds_dir.mkdir(parents=True, exist_ok=True)
    qrels_dir.mkdir(parents=True, exist_ok=True)

    corpus_url = f"https://huggingface.co/datasets/BeIR/{dataset_name}/resolve/main/corpus/corpus-00000-of-00001.parquet"
    queries_url = f"https://huggingface.co/datasets/BeIR/{dataset_name}/resolve/main/queries/queries-00000-of-00001.parquet"
    qrels_url = f"https://huggingface.co/datasets/BeIR/{dataset_name}-qrels/resolve/main/test.tsv"

    corpus_pq = ds_dir / "corpus.parquet"
    queries_pq = ds_dir / "queries.parquet"
    qrels_tsv = qrels_dir / "test.tsv"

    with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
        for url, dest in ((corpus_url, corpus_pq), (queries_url, queries_pq), (qrels_url, qrels_tsv)):
            resp = client.get(url)
            resp.raise_for_status()
            dest.write_bytes(resp.content)

    c_df = pd.read_parquet(corpus_pq)
    with (ds_dir / "corpus.jsonl").open("w", encoding="utf-8") as f:
        for rec in c_df.to_dict(orient="records"):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    q_df = pd.read_parquet(queries_pq)
    with (ds_dir / "queries.jsonl").open("w", encoding="utf-8") as f:
        for rec in q_df.to_dict(orient="records"):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    corpus_pq.unlink(missing_ok=True)
    queries_pq.unlink(missing_ok=True)
    return (ds_dir / "corpus.jsonl").exists() and (ds_dir / "queries.jsonl").exists()


def download_and_extract_beir(dataset_name: str, cache_dir: Path | None = None) -> Path:
    """Download and extract a standard BEIR dataset (HuggingFace BeIR mirror or UKP zip)."""
    root = cache_dir or (PROJECT_ROOT / "data" / "benchmarks")
    root.mkdir(parents=True, exist_ok=True)
    ds_dir = root / dataset_name
    if (ds_dir / "corpus.jsonl").exists() and (ds_dir / "queries.jsonl").exists():
        return ds_dir

    # Prefer fast HuggingFace BeIR parquet + qrels TSV mirror, fallback to UKP zip
    try:
        if _download_beir_from_hf(dataset_name, ds_dir):
            return ds_dir
    except Exception:
        pass

    zip_path = root / f"{dataset_name}.zip"
    if not zip_path.exists() or not zipfile.is_zipfile(zip_path):
        part_path = root / f"{dataset_name}.zip.part"
        url = f"{BEIR_BASE_URL}/{dataset_name}.zip"
        with httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True) as client:
            with client.stream("GET", url) as resp:
                resp.raise_for_status()
                with part_path.open("wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        f.write(chunk)
        part_path.replace(zip_path)

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(root)
    if not (ds_dir / "corpus.jsonl").exists():
        raise FileNotFoundError(f"Expected {ds_dir / 'corpus.jsonl'} after extracting {zip_path}")
    return ds_dir


def load_beir_benchmark(
    dataset_name: str = "scifact",
    cache_dir: Path | None = None,
    max_queries: int | None = None,
    max_corpus: int | None = None,
    seed: int = 42,
) -> tuple[list[Document], list[PublicBenchmarkSample]]:
    """Load BEIR corpus Documents and test queries with ground-truth qrels."""
    ds_dir = download_and_extract_beir(dataset_name, cache_dir=cache_dir)

    qrels_path = ds_dir / "qrels" / "test.tsv"
    if not qrels_path.exists():
        qrels_path = ds_dir / "qrels" / "dev.tsv"

    qrels: dict[str, dict[str, int]] = {}
    with qrels_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            qid = str(row["query-id"])
            cid = str(row["corpus-id"])
            score = int(float(row["score"]))
            if score > 0:
                qrels.setdefault(qid, {})[cid] = score

    queries_map: dict[str, str] = {}
    with (ds_dir / "queries.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            qid = str(obj["_id"])
            if qid in qrels:
                queries_map[qid] = str(obj["text"]).strip()

    selected_qids = sorted(queries_map.keys())
    if max_queries is not None and max_queries < len(selected_qids):
        rng = random.Random(seed)
        selected_qids = sorted(rng.sample(selected_qids, max_queries))

    gold_cids: set[str] = set()
    samples: list[PublicBenchmarkSample] = []
    for qid in selected_qids:
        gold_cids.update(qrels[qid].keys())
        samples.append(
            PublicBenchmarkSample(
                query_id=qid,
                query=queries_map[qid],
                relevant_docs=qrels[qid],
            )
        )

    all_corpus_records: list[dict[str, Any]] = []
    gold_records: list[dict[str, Any]] = []
    distractor_records: list[dict[str, Any]] = []
    with (ds_dir / "corpus.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            cid = str(obj["_id"])
            all_corpus_records.append(obj)
            if cid in gold_cids:
                gold_records.append(obj)
            else:
                distractor_records.append(obj)

    if max_corpus is not None and max_corpus < len(all_corpus_records):
        needed_distractors = max(0, max_corpus - len(gold_records))
        rng = random.Random(seed)
        chosen_distractors = (
            rng.sample(distractor_records, min(needed_distractors, len(distractor_records)))
            if needed_distractors > 0
            else []
        )
        selected_records = gold_records + chosen_distractors
    else:
        selected_records = all_corpus_records

    documents: list[Document] = []
    for obj in selected_records:
        cid = str(obj["_id"])
        title = str(obj.get("title") or "").strip()
        body = str(obj.get("text") or "").strip()
        text = f"{title}\n\n{body}".strip() if title else body
        if not text:
            continue
        documents.append(
            Document(
                page_content=text[:2500],
                metadata={
                    "doc_id": cid,
                    "source": cid,
                    "title": title or cid,
                    "chunk_id": f"{dataset_name}::{cid}",
                    "tenant_id": f"bench_{dataset_name}",
                    "page": 1,
                },
            )
        )

    return documents, samples


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * pct
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def evaluate_public_benchmark(
    dataset_name: str = "scifact",
    settings: Settings | None = None,
    max_queries: int | None = None,
    max_corpus: int | None = None,
    top_k: int = 10,
    rerank_candidate_k: int = 20,
    rerank_max_chars: int = 1500,
    adaptive_rerank: bool = False,
    output_dir: Path | None = None,
    bench_db_dir: Path | None = None,
    force_reindex: bool = False,
) -> tuple[list[PublicBenchmarkStageResult], dict[str, Any], Path, Path]:
    """Index a public BEIR dataset and benchmark similarity vs hybrid vs hybrid_rerank."""
    base_settings = settings or Settings()
    db_root = bench_db_dir or (PROJECT_ROOT / "data" / "benchmarks" / f"chroma_{dataset_name}")
    db_root.mkdir(parents=True, exist_ok=True)

    bench_settings = base_settings.model_copy(
        update={
            "chroma_persist_dir": db_root,
            "chroma_collection_name": f"beir_{dataset_name}",
            "retrieval_candidate_k": max(20, rerank_candidate_k),
            "rerank_candidate_k": rerank_candidate_k,
            "rerank_max_chars": rerank_max_chars,
            "retrieval_final_k": top_k,
            "adaptive_rerank": adaptive_rerank,
            "database_url": "",
        }
    )

    documents, samples = load_beir_benchmark(
        dataset_name=dataset_name,
        max_queries=max_queries,
        max_corpus=max_corpus,
    )

    retriever = HybridRetriever(settings=bench_settings)
    tenant_id = f"bench_{dataset_name}"
    if force_reindex or retriever.collection_count(tenant_id=tenant_id) != len(documents):
        # Batch upsert to ChromaDB cleanly to avoid exceeding SQLite parameter limits
        retriever.ingest_documents([], reset=True, tenant_id=tenant_id)
        batch_size = 500
        for i in range(0, len(documents), batch_size):
            batch = documents[i : i + batch_size]
            ids = [str(d.metadata["chunk_id"]) for d in batch]
            retriever.vector_store.add_documents(documents=batch, ids=ids)
        retriever.bm25_store.build(documents)

    # Warm up models before timing
    _ = retriever.embeddings
    _ = retriever.reranker

    stages: tuple[RetrievalMode, ...] = ("similarity", "hybrid", "hybrid_rerank")
    results: list[PublicBenchmarkStageResult] = []
    per_stage_by_qid: dict[str, dict[str, dict[str, Any]]] = {}

    for mode in stages:
        latencies: list[float] = []
        per_query_rows: list[dict[str, Any]] = []
        ndcgs, mrrs, rec10s, hit10s, rec4s, hit4s = [], [], [], [], [], []

        for sample in samples:
            t0 = time.perf_counter()
            chunks = retriever.retrieve(
                query=sample.query,
                mode=mode,
                k=top_k,
                candidate_k=max(20, rerank_candidate_k),
                tenant_id=tenant_id,
                use_cache=False,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)

            ranked_ids = [str(c.metadata.get("doc_id") or c.metadata.get("source", "")) for c in chunks]
            metrics = compute_ir_metrics(ranked_ids, sample.relevant_docs)

            ndcgs.append(metrics["ndcg@10"])
            mrrs.append(metrics["mrr@10"])
            rec10s.append(metrics["recall@10"])
            hit10s.append(metrics["hit@10"])
            rec4s.append(metrics["recall@4"])
            hit4s.append(metrics["hit@4"])

            row = {
                "query_id": sample.query_id,
                "query": sample.query,
                "gold_doc_ids": sorted(sample.relevant_docs.keys()),
                "top_doc_ids": ranked_ids[:5],
                "top_titles": [str(c.metadata.get("title", ""))[:90] for c in chunks[:3]],
                "latency_ms": round(elapsed_ms, 2),
                **{k: round(v, 4) for k, v in metrics.items()},
            }
            per_query_rows.append(row)
            per_stage_by_qid.setdefault(mode, {})[sample.query_id] = row

        sorted_lat = sorted(latencies)
        n = len(samples) or 1
        results.append(
            PublicBenchmarkStageResult(
                dataset=dataset_name,
                mode=mode,
                corpus_size=len(documents),
                num_queries=len(samples),
                ndcg_at_10=round(sum(ndcgs) / n, 4),
                mrr_at_10=round(sum(mrrs) / n, 4),
                recall_at_10=round(sum(rec10s) / n, 4),
                hit_at_10=round(sum(hit10s) / n, 4),
                recall_at_4=round(sum(rec4s) / n, 4),
                hit_at_4=round(sum(hit4s) / n, 4),
                avg_ms=round(statistics.mean(latencies), 2) if latencies else 0.0,
                p50_ms=round(_percentile(sorted_lat, 0.50), 2),
                p95_ms=round(_percentile(sorted_lat, 0.95), 2),
                per_query=per_query_rows,
            )
        )

    failure_analysis = analyze_failure_cases(samples, per_stage_by_qid)
    json_path, md_path = save_public_benchmark_reports(
        dataset_name=dataset_name,
        results=results,
        failure_analysis=failure_analysis,
        output_dir=output_dir,
    )
    return results, failure_analysis, json_path, md_path


def analyze_failure_cases(
    samples: list[PublicBenchmarkSample],
    per_stage_by_qid: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Identify queries where similarity-only failed while hybrid or hybrid_rerank succeeded."""
    sim_map = per_stage_by_qid.get("similarity", {})
    hyb_map = per_stage_by_qid.get("hybrid", {})
    rrk_map = per_stage_by_qid.get("hybrid_rerank", {})

    sim_fail_hybrid_recover_top4: list[dict[str, Any]] = []
    sim_fail_rerank_recover_top4: list[dict[str, Any]] = []
    rerank_promoted_over_hybrid: list[dict[str, Any]] = []
    all_failed_top10: list[dict[str, Any]] = []

    for s in samples:
        qid = s.query_id
        sr = sim_map.get(qid, {})
        hr = hyb_map.get(qid, {})
        rr = rrk_map.get(qid, {})

        sim_hit4 = sr.get("hit@4", 0.0)
        sim_hit10 = sr.get("hit@10", 0.0)
        hyb_hit4 = hr.get("hit@4", 0.0)
        rrk_hit4 = rr.get("hit@4", 0.0)
        rrk_hit10 = rr.get("hit@10", 0.0)

        entry = {
            "query_id": qid,
            "query": s.query,
            "gold_doc_ids": sorted(s.relevant_docs.keys()),
            "similarity": {
                "hit@4": sim_hit4,
                "hit@10": sim_hit10,
                "mrr@10": sr.get("mrr@10", 0.0),
                "first_rank": int(sr.get("first_relevant_rank", 0)),
                "top_doc_ids": sr.get("top_doc_ids", []),
            },
            "hybrid": {
                "hit@4": hyb_hit4,
                "hit@10": hr.get("hit@10", 0.0),
                "mrr@10": hr.get("mrr@10", 0.0),
                "first_rank": int(hr.get("first_relevant_rank", 0)),
                "top_doc_ids": hr.get("top_doc_ids", []),
            },
            "hybrid_rerank": {
                "hit@4": rrk_hit4,
                "hit@10": rrk_hit10,
                "mrr@10": rr.get("mrr@10", 0.0),
                "first_rank": int(rr.get("first_relevant_rank", 0)),
                "top_doc_ids": rr.get("top_doc_ids", []),
            },
        }

        if sim_hit4 == 0.0 and hyb_hit4 == 1.0:
            sim_fail_hybrid_recover_top4.append(entry)
        if sim_hit4 == 0.0 and rrk_hit4 == 1.0:
            sim_fail_rerank_recover_top4.append(entry)
        if rr.get("mrr@10", 0.0) > hr.get("mrr@10", 0.0) and rr.get("mrr@10", 0.0) > sr.get("mrr@10", 0.0):
            rerank_promoted_over_hybrid.append(entry)
        if sim_hit10 == 0.0 and hr.get("hit@10", 0.0) == 0.0 and rrk_hit10 == 0.0:
            all_failed_top10.append(entry)

    # Sort best recoveries (where similarity missed top-10 completely or ranked low, and hybrid_rerank hit rank #1)
    sim_fail_rerank_recover_top4.sort(
        key=lambda x: (
            x["similarity"]["hit@10"],
            -x["hybrid_rerank"]["mrr@10"],
        )
    )
    rerank_promoted_over_hybrid.sort(
        key=lambda x: -(x["hybrid_rerank"]["mrr@10"] - max(x["hybrid"]["mrr@10"], x["similarity"]["mrr@10"]))
    )

    return {
        "counts": {
            "total_queries": len(samples),
            "similarity_missed_top4": sum(1 for s in samples if sim_map.get(s.query_id, {}).get("hit@4", 0.0) == 0.0),
            "similarity_missed_top10": sum(1 for s in samples if sim_map.get(s.query_id, {}).get("hit@10", 0.0) == 0.0),
            "hybrid_recovered_top4": len(sim_fail_hybrid_recover_top4),
            "hybrid_rerank_recovered_top4": len(sim_fail_rerank_recover_top4),
            "rerank_promoted_over_hybrid": len(rerank_promoted_over_hybrid),
            "all_stages_missed_top10": len(all_failed_top10),
        },
        "similarity_fail_rerank_wins": sim_fail_rerank_recover_top4[:15],
        "rerank_promotions": rerank_promoted_over_hybrid[:15],
        "all_stages_failures": all_failed_top10[:10],
    }


def save_public_benchmark_reports(
    dataset_name: str,
    results: list[PublicBenchmarkStageResult],
    failure_analysis: dict[str, Any],
    output_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Save JSON and Markdown reports for the public BEIR benchmark."""
    out_dir = output_dir or (PROJECT_ROOT / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / f"public_benchmark_{dataset_name}.json"
    md_path = out_dir / f"public_benchmark_{dataset_name}.md"

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": dataset_name,
        "stages": [
            {k: v for k, v in asdict(r).items() if k != "per_query"}
            for r in results
        ],
        "failure_analysis": failure_analysis,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    counts = failure_analysis.get("counts", {})
    lines = [
        f"# Public Benchmark Evaluation — BEIR `{dataset_name}`",
        "",
        f"Generated at: `{payload['generated_at']}`",
        "",
        f"- **Corpus Size**: {results[0].corpus_size if results else 0} real documents",
        f"- **Queries Evaluated**: {results[0].num_queries if results else 0}",
        f"- **Similarity-Only Top-4 Misses**: {counts.get('similarity_missed_top4', 0)} / {counts.get('total_queries', 0)}",
        f"- **Recovered into Top-4 by Hybrid (BM25 + RRF)**: {counts.get('hybrid_recovered_top4', 0)}",
        f"- **Recovered into Top-4 by Hybrid + Cross-Encoder Rerank**: {counts.get('hybrid_rerank_recovered_top4', 0)}",
        f"- **Queries Promoted Higher by Reranker over Hybrid**: {counts.get('rerank_promoted_over_hybrid', 0)}",
        "",
        "| Stage | NDCG@10 | MRR@10 | Recall@10 | Hit@10 | Recall@4 | Hit@4 | Avg (ms) | P50 (ms) | P95 (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| `{r.mode}` | {r.ndcg_at_10:.4f} | {r.mrr_at_10:.4f} | {r.recall_at_10:.4f} | "
            f"{r.hit_at_10:.4f} | {r.recall_at_4:.4f} | {r.hit_at_4:.4f} | "
            f"{r.avg_ms:.1f} | {r.p50_ms:.1f} | {r.p95_ms:.1f} |"
        )

    lines.extend(["", "## Sample Failure Cases Where `similarity` Failed and `hybrid` / `hybrid_rerank` Won", ""])
    wins = failure_analysis.get("similarity_fail_rerank_wins", [])[:8]
    if not wins:
        lines.append("_No top-4 similarity failures recovered in this slice._")
    else:
        lines.append("| Query ID | Query | Gold Doc(s) | Similarity Rank | Hybrid Rank | Hybrid+Rerank Rank |")
        lines.append("|---|---|---|---:|---:|---:|")
        for w in wins:
            s_rk = w["similarity"]["first_rank"] or "Miss (>10)"
            h_rk = w["hybrid"]["first_rank"] or "Miss (>10)"
            r_rk = w["hybrid_rerank"]["first_rank"] or "Miss (>10)"
            q_txt = w["query"].replace("|", "/")[:90]
            gold = ", ".join(w["gold_doc_ids"])
            lines.append(f"| `{w['query_id']}` | {q_txt} | `{gold}` | {s_rk} | {h_rk} | **{r_rk}** |")

    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path
