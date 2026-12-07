export type RetrievalMode = "hybrid_rerank" | "hybrid" | "similarity";

export interface TenantInfo {
  id: string;
  name: string;
  slug: string;
  plan: string;
  monthly_query_limit: number;
  monthly_doc_limit: number;
  queries_used: number;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  role: string;
  tenant: TenantInfo;
}

export interface ThreadSummary {
  thread_id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ToolCallDetail {
  tool_name: string;
  args: Record<string, unknown>;
  output_preview: string;
}

export interface RetrievedChunk {
  chunk_id: string;
  source: string;
  page: number;
  stage: string;
  dense_score: number | null;
  sparse_score: number | null;
  rrf_score: number | null;
  rerank_score: number | null;
  content: string;
}

export interface LiveToolStep {
  id: string;
  tool: string;
  args: Record<string, unknown>;
  status: "running" | "done";
  output_preview?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools_used?: string[];
  tool_calls_detail?: ToolCallDetail[];
  retrieved_chunks?: RetrievedChunk[];
  latency_seconds?: number;
  retrieval_mode?: string;
  model_name?: string;
  live_steps?: LiveToolStep[];
  isStreaming?: boolean;
}

export interface DocumentItem {
  id: string;
  filename: string;
  file_size: number;
  chunk_count: number;
  status: "queued" | "processing" | "indexed" | "failed" | string;
  error_message: string;
  job_id: string;
  created_at: string;
}

export interface EvalStageResult {
  mode: string;
  num_samples: number;
  context_precision: number | null;
  context_recall: number | null;
  faithfulness: number | null;
  answer_relevancy: number | null;
  source_hit_rate: number;
  term_recall: number;
  mrr: number;
  avg_retrieval_ms: number;
  num_unanswerable?: number;
  abstention_accuracy?: number | null;
}

export interface EvalReport {
  generated_at: string | null;
  stages: EvalStageResult[];
}

export interface Benchmark60qReport {
  generated_at: string | null;
  dataset_total: number;
  answerable_count?: number;
  adversarial_unanswerable_count?: number;
  baseline_hybrid_rerank_avg_ms?: number;
  optimized_hybrid_rerank_avg_ms?: number;
  latency_reduction_pct?: number;
  llm_abstention_accuracy?: number;
  llm_abstention_passed?: number;
  llm_abstention_total?: number;
  stages: EvalStageResult[];
}

export interface TelemetryData {
  total_runs: number;
  p50_seconds: number;
  p95_seconds: number;
  mean_seconds: number;
  success_rate: number;
  tool_counts: Record<string, number>;
  recent_runs: Array<{
    timestamp: string;
    thread_id: string;
    retrieval_mode: string;
    model_name: string;
    latency_seconds: number;
    tools_used: string[];
    success: boolean;
  }>;
  langsmith: {
    source: string;
    total_runs: number;
    p50_seconds: number;
    p95_seconds: number;
    mean_seconds: number;
    success_rate: number;
  } | null;
  quota: {
    plan: string;
    queries_used: number;
    monthly_query_limit: number;
    monthly_doc_limit: number;
  };
}

export interface BillingPlan {
  id: "free" | "pro" | "enterprise";
  name: string;
  price_usd: number;
  monthly_query_limit: number;
  monthly_doc_limit: number;
  features: string[];
}
