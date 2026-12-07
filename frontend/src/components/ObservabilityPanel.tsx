"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  CheckCircle,
  Clock,
  FlaskConical,
  Loader2,
  RefreshCw,
} from "lucide-react";
import {
  fetchBenchmark60q,
  fetchEvaluationReport,
  fetchTelemetry,
  runEvaluation,
} from "@/lib/api";
import type { Benchmark60qReport, EvalReport, TelemetryData } from "@/lib/types";

export function ObservabilityPanel() {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [bench60, setBench60] = useState<Benchmark60qReport | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [runningEval, setRunningEval] = useState<"none" | "offline" | "ragas">(
    "none"
  );
  const [error, setError] = useState("");

  async function loadAll() {
    setError("");
    try {
      const [rep, b60, tel] = await Promise.all([
        fetchEvaluationReport(),
        fetchBenchmark60q(),
        fetchTelemetry(),
      ]);
      setReport(rep);
      setBench60(b60);
      setTelemetry(tel);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load metrics.");
    }
  }

  useEffect(() => {
    let active = true;
    Promise.all([fetchEvaluationReport(), fetchBenchmark60q(), fetchTelemetry()])
      .then(([rep, b60, tel]) => {
        if (!active) return;
        setReport(rep);
        setBench60(b60);
        setTelemetry(tel);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load metrics.");
      });
    return () => {
      active = false;
    };
  }, []);

  async function triggerEval(retrievalOnly: boolean) {
    setError("");
    setRunningEval(retrievalOnly ? "offline" : "ragas");
    try {
      const updated = await runEvaluation(retrievalOnly);
      setReport(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed.");
    } finally {
      setRunningEval("none");
    }
  }

  const maxToolCount = telemetry
    ? Math.max(1, ...Object.values(telemetry.tool_counts))
    : 1;

  return (
    <div className="flex-1 overflow-y-auto p-6 lg:p-10 bg-[#3C3F47]">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">
              RAGAS Benchmarks & LangSmith Observability
            </h1>
              <p className="text-xs text-zinc-400 mt-1">
                Latency telemetry paired with 3-stage retrieval &amp; adversarial abstention evaluation across{" "}
                {report?.stages?.[0]?.num_samples ?? 60} golden &amp; unanswerable QA pairs.
              </p>
          </div>
          <button
            type="button"
            onClick={loadAll}
            className="px-3.5 py-2 rounded-xl bg-[#090A0E] hover:bg-black border border-zinc-600/50 text-xs font-medium text-white inline-flex items-center gap-1.5 cursor-pointer self-start"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh Telemetry
          </button>
        </div>

        {error && (
          <div className="p-3.5 rounded-xl bg-red-950/60 border border-red-700/60 text-xs text-red-200">
            {error}
          </div>
        )}

        {/* KPI Cards */}
        {telemetry && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-4">
              <div className="text-xs text-zinc-300 flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5 text-zinc-200" />
                Total Runs
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.total_runs}
              </div>
              <div className="text-[11px] text-zinc-300 mt-1">
                Success rate {(telemetry.success_rate * 100).toFixed(0)}%
              </div>
            </div>

            <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-4">
              <div className="text-xs text-zinc-300 flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-zinc-200" />
                P50 / P95 Latency
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.p50_seconds.toFixed(2)}s
              </div>
              <div className="text-[11px] text-zinc-300 mt-1">
                P95: {telemetry.p95_seconds.toFixed(2)}s
              </div>
            </div>

            <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-4">
              <div className="text-xs text-zinc-300 flex items-center gap-1.5">
                <CheckCircle className="w-3.5 h-3.5 text-zinc-200" />
                LangSmith Traced Runs
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.langsmith ? telemetry.langsmith.total_runs : "Local"}
              </div>
              <div className="text-[11px] text-zinc-300 mt-1">
                {telemetry.langsmith
                  ? `Remote P50: ${telemetry.langsmith.p50_seconds}s`
                  : "Set LANGCHAIN_API_KEY for remote"}
              </div>
            </div>

            <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-4">
              <div className="text-xs text-zinc-300 flex items-center gap-1.5">
                <BarChart3 className="w-3.5 h-3.5 text-zinc-200" />
                Best Context Precision
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {report?.stages.find((s) => s.mode === "hybrid_rerank")
                  ?.context_precision !== null &&
                report?.stages.find((s) => s.mode === "hybrid_rerank")
                  ?.context_precision !== undefined
                  ? report.stages
                      .find((s) => s.mode === "hybrid_rerank")!
                      .context_precision!.toFixed(3)
                  : "—"}
              </div>
              <div className="text-[11px] text-zinc-300 mt-1">
                Stage: hybrid_rerank
              </div>
            </div>
          </div>
        )}

        {/* 3-Stage RAGAS Table & Visual Comparison */}
        <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white flex items-center gap-2">
                <FlaskConical className="w-4 h-4 text-zinc-200" />
                3-Stage RAGAS Pipeline Comparison
              </h2>
              <p className="text-xs text-zinc-300 mt-0.5">
                similarity (Chroma) vs hybrid (Chroma + BM25 RRF) vs
                hybrid_rerank (+ Cross-Encoder)
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => triggerEval(true)}
                disabled={runningEval !== "none"}
                className="px-3 py-1.5 rounded-xl bg-[#444852] hover:bg-[#505561] border border-zinc-500/40 text-xs text-white inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              >
                {runningEval === "offline" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                Run Offline Diagnostics
              </button>
              <button
                type="button"
                onClick={() => triggerEval(false)}
                disabled={runningEval !== "none"}
                className="px-3 py-1.5 rounded-xl bg-[#090A0E] hover:bg-black border border-zinc-600/50 text-white font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              >
                {runningEval === "ragas" && (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                )}
                Run Full RAGAS (Groq)
              </button>
            </div>
          </div>

          {report && report.stages.length > 0 ? (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-sm border-collapse">
                  <thead>
                    <tr className="border-b border-zinc-600/60 text-xs text-zinc-300">
                      <th className="py-2.5 px-3 text-left">Stage</th>
                      <th className="py-2.5 px-3 text-right">Context Prec.</th>
                      <th className="py-2.5 px-3 text-right">Context Recall</th>
                      <th className="py-2.5 px-3 text-right">Faithfulness</th>
                      <th className="py-2.5 px-3 text-right">Ans. Relevancy</th>
                      <th className="py-2.5 px-3 text-right">MRR</th>
                      <th className="py-2.5 px-3 text-right">Abstention</th>
                      <th className="py-2.5 px-3 text-right">Avg (ms)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-600/40 font-mono text-xs">
                    {report.stages.map((st) => (
                      <tr key={st.mode} className="hover:bg-[#444852]/70">
                        <td className="py-3 px-3 text-white font-semibold">
                          {st.mode}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-100">
                          {st.context_precision?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-100">
                          {st.context_recall?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-100">
                          {st.faithfulness?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-100">
                          {st.answer_relevancy?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-white font-semibold">
                          {st.mrr.toFixed(3)}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-100">
                          {st.abstention_accuracy !== null && st.abstention_accuracy !== undefined
                            ? st.abstention_accuracy.toFixed(3)
                            : "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-zinc-200">
                          {st.avg_retrieval_ms.toFixed(0)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Clean Metric Bars */}
              <div className="grid sm:grid-cols-3 gap-4 pt-2">
                {report.stages.map((st) => {
                  const cp = st.context_precision ?? 0;
                  const cr = st.context_recall ?? 0;
                  const mrr = st.mrr ?? 0;
                  return (
                    <div
                      key={st.mode}
                      className="p-3.5 rounded-xl bg-[#444852] border border-zinc-500/40 space-y-2.5"
                    >
                      <div className="text-xs font-mono font-semibold text-white">
                        {st.mode}
                      </div>
                      <MetricBar
                        label="Context Precision"
                        value={cp}
                        color="bg-[#090A0E]"
                      />
                      <MetricBar
                        label="Context Recall"
                        value={cr}
                        color="bg-zinc-200"
                      />
                      <MetricBar label="MRR" value={mrr} color="bg-zinc-900" />
                    </div>
                  );
                })}
              </div>
            </>
          ) : (
              <div className="text-xs text-zinc-300 py-6 text-center">
              No evaluation report found yet.
            </div>
          )}
        </div>

        {/* 60-Question Adversarial, Abstention & Latency Benchmark */}
        {bench60 && bench60.dataset_total > 0 && (
          <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-6 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">
                  {bench60.dataset_total}-Question Adversarial, Abstention &amp; CPU Latency Benchmark
                </h2>
                <p className="text-xs text-zinc-300 mt-0.5">
                  {bench60.answerable_count ?? 45} answerable (numeric, paraphrase, multi-hop) +{" "}
                  {bench60.adversarial_unanswerable_count ?? 15} unanswerable traps
                </p>
              </div>
              <div className="flex flex-wrap gap-2 text-xs font-mono">
                {bench60.latency_reduction_pct !== undefined && (
                  <span className="px-2.5 py-1 rounded-lg bg-[#090A0E] text-white border border-zinc-600/50">
                    CPU Rerank: {bench60.baseline_hybrid_rerank_avg_ms?.toFixed(0)}ms →{" "}
                    {bench60.optimized_hybrid_rerank_avg_ms?.toFixed(0)}ms (-{bench60.latency_reduction_pct}%)
                  </span>
                )}
                {bench60.llm_abstention_passed !== undefined && (
                  <span className="px-2.5 py-1 rounded-lg bg-[#090A0E] text-white border border-zinc-600/50">
                    LLM Abstention: {bench60.llm_abstention_passed}/{bench60.llm_abstention_total} (
                    {((bench60.llm_abstention_accuracy ?? 0) * 100).toFixed(0)}%)
                  </span>
                )}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm border-collapse">
                <thead>
                  <tr className="border-b border-zinc-600/60 text-xs text-zinc-300">
                    <th className="py-2 px-3 text-left">Stage</th>
                    <th className="py-2 px-3 text-right">Samples</th>
                    <th className="py-2 px-3 text-right">Source Hit@k</th>
                    <th className="py-2 px-3 text-right">Term Recall</th>
                    <th className="py-2 px-3 text-right">MRR</th>
                    <th className="py-2 px-3 text-right">Avg (ms)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-600/40 font-mono text-xs">
                  {bench60.stages.map((st) => (
                    <tr key={st.mode} className="hover:bg-[#444852]/70">
                      <td className="py-2.5 px-3 text-white font-semibold">{st.mode}</td>
                      <td className="py-2.5 px-3 text-right text-zinc-100">{st.num_samples}</td>
                      <td className="py-2.5 px-3 text-right text-zinc-100">{st.source_hit_rate.toFixed(3)}</td>
                      <td className="py-2.5 px-3 text-right text-zinc-100">{st.term_recall.toFixed(3)}</td>
                      <td className="py-2.5 px-3 text-right text-white font-semibold">{st.mrr.toFixed(3)}</td>
                      <td className="py-2.5 px-3 text-right text-zinc-200">{st.avg_retrieval_ms.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Tool Distribution & Recent Runs */}
        {telemetry && (
          <div className="grid lg:grid-cols-3 gap-6">
            <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 p-5 space-y-3">
              <h3 className="text-sm font-semibold text-white">
                Autonomous Tool Selection
              </h3>
              {Object.keys(telemetry.tool_counts).length === 0 ? (
                <p className="text-xs text-zinc-300">No runs recorded yet.</p>
              ) : (
                Object.entries(telemetry.tool_counts).map(([tool, count]) => (
                  <div key={tool} className="space-y-1">
                    <div className="flex justify-between text-xs">
                      <span className="font-mono text-zinc-100">{tool}</span>
                      <span className="font-mono text-white">{count}</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-[#444852] overflow-hidden">
                      <div
                        className="h-full bg-[#090A0E] rounded-full"
                        style={{ width: `${(count / maxToolCount) * 100}%` }}
                      />
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="lg:col-span-2 rounded-2xl bg-[#32353C] border border-zinc-500/40 p-5 overflow-hidden">
              <h3 className="text-sm font-semibold text-white mb-3">
                Recent Executions
              </h3>
              {telemetry.recent_runs.length === 0 ? (
                <p className="text-xs text-zinc-300">
                  Start chatting in the Workbench to see live traces here.
                </p>
              ) : (
                <div className="overflow-x-auto max-h-64 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-zinc-300 border-b border-zinc-600/60">
                        <th className="py-2 text-left">Mode</th>
                        <th className="py-2 text-left">Tools</th>
                        <th className="py-2 text-right">Latency</th>
                        <th className="py-2 text-right">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-600/40 font-mono">
                      {telemetry.recent_runs.map((r, i) => (
                        <tr key={i}>
                          <td className="py-2 text-zinc-200">{r.retrieval_mode}</td>
                          <td className="py-2 text-white">
                            {r.tools_used.length > 0
                              ? r.tools_used.join(", ")
                              : "direct_llm"}
                          </td>
                          <td className="py-2 text-right text-zinc-100">
                            {r.latency_seconds}s
                          </td>
                          <td className="py-2 text-right">
                            <span
                              className={
                                r.success ? "text-zinc-100" : "text-red-300"
                              }
                            >
                              {r.success ? "OK" : "ERR"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function MetricBar({
  label,
  value,
  color,
}: {
  label: string;
  value: number;
  color: string;
}) {
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-[11px]">
        <span className="text-zinc-200">{label}</span>
        <span className="font-mono text-white">{value.toFixed(3)}</span>
      </div>
      <div className="h-1.5 rounded-full bg-[#32353C] overflow-hidden">
        <div
          className={`h-full rounded-full ${color}`}
          style={{ width: `${Math.min(100, Math.max(0, value * 100))}%` }}
        />
      </div>
    </div>
  );
}
