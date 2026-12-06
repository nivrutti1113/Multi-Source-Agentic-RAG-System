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
  fetchEvaluationReport,
  fetchTelemetry,
  runEvaluation,
} from "@/lib/api";
import type { EvalReport, TelemetryData } from "@/lib/types";

export function ObservabilityPanel() {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [runningEval, setRunningEval] = useState<"none" | "offline" | "ragas">(
    "none"
  );
  const [error, setError] = useState("");

  async function loadAll() {
    setError("");
    try {
      const [rep, tel] = await Promise.all([
        fetchEvaluationReport(),
        fetchTelemetry(),
      ]);
      setReport(rep);
      setTelemetry(tel);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load metrics.");
    }
  }

  useEffect(() => {
    let active = true;
    Promise.all([fetchEvaluationReport(), fetchTelemetry()])
      .then(([rep, tel]) => {
        if (!active) return;
        setReport(rep);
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
    <div className="flex-1 overflow-y-auto p-6 lg:p-10">
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">
              RAGAS Benchmarks & LangSmith Observability
            </h1>
            <p className="text-sm text-zinc-400 mt-1">
              Real-time tenant latency telemetry paired with 3-stage retrieval
              evaluation across 8 golden QA pairs.
            </p>
          </div>
          <button
            type="button"
            onClick={loadAll}
            className="px-3.5 py-2 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-xs font-medium text-zinc-200 inline-flex items-center gap-1.5 cursor-pointer self-start"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh Telemetry
          </button>
        </div>

        {error && (
          <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-300">
            {error}
          </div>
        )}

        {/* KPI Cards */}
        {telemetry && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-2xl bg-[#10141D] border border-white/10 p-4">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <Activity className="w-3.5 h-3.5 text-amber-400" />
                Workspace Runs
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.total_runs}
              </div>
              <div className="text-[11px] text-zinc-500 mt-1">
                {telemetry.quota.queries_used}/{telemetry.quota.monthly_query_limit}{" "}
                monthly quota
              </div>
            </div>

            <div className="rounded-2xl bg-[#10141D] border border-white/10 p-4">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-emerald-400" />
                P50 / P95 Latency
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.p50_seconds.toFixed(2)}s
              </div>
              <div className="text-[11px] text-zinc-500 mt-1">
                P95: {telemetry.p95_seconds.toFixed(2)}s · Success{" "}
                {(telemetry.success_rate * 100).toFixed(0)}%
              </div>
            </div>

            <div className="rounded-2xl bg-[#10141D] border border-white/10 p-4">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <CheckCircle className="w-3.5 h-3.5 text-sky-400" />
                LangSmith Traced Runs
              </div>
              <div className="text-2xl font-semibold text-white mt-2 font-mono">
                {telemetry.langsmith ? telemetry.langsmith.total_runs : "Local"}
              </div>
              <div className="text-[11px] text-zinc-500 mt-1">
                {telemetry.langsmith
                  ? `Remote P50: ${telemetry.langsmith.p50_seconds}s`
                  : "Set LANGCHAIN_API_KEY for remote"}
              </div>
            </div>

            <div className="rounded-2xl bg-[#10141D] border border-white/10 p-4">
              <div className="text-xs text-zinc-400 flex items-center gap-1.5">
                <BarChart3 className="w-3.5 h-3.5 text-violet-400" />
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
              <div className="text-[11px] text-zinc-500 mt-1">
                Stage: hybrid_rerank
              </div>
            </div>
          </div>
        )}

        {/* 3-Stage RAGAS Table & Visual Comparison */}
        <div className="rounded-2xl bg-[#10141D] border border-white/10 p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white flex items-center gap-2">
                <FlaskConical className="w-4 h-4 text-amber-400" />
                3-Stage RAGAS Pipeline Comparison
              </h2>
              <p className="text-xs text-zinc-400 mt-0.5">
                similarity (Chroma) vs hybrid (Chroma + BM25 RRF) vs
                hybrid_rerank (+ Cross-Encoder)
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => triggerEval(true)}
                disabled={runningEval !== "none"}
                className="px-3 py-1.5 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-xs text-zinc-200 inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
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
                className="px-3 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-zinc-950 font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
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
                    <tr className="border-b border-white/10 text-xs text-zinc-400">
                      <th className="py-2.5 px-3 text-left">Stage</th>
                      <th className="py-2.5 px-3 text-right">Context Prec.</th>
                      <th className="py-2.5 px-3 text-right">Context Recall</th>
                      <th className="py-2.5 px-3 text-right">Faithfulness</th>
                      <th className="py-2.5 px-3 text-right">Ans. Relevancy</th>
                      <th className="py-2.5 px-3 text-right">MRR</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5 font-mono text-xs">
                    {report.stages.map((st) => (
                      <tr key={st.mode} className="hover:bg-white/[0.02]">
                        <td className="py-3 px-3 text-amber-300 font-semibold">
                          {st.mode}
                        </td>
                        <td className="py-3 px-3 text-right text-white">
                          {st.context_precision?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-white">
                          {st.context_recall?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-white">
                          {st.faithfulness?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-white">
                          {st.answer_relevancy?.toFixed(3) ?? "N/A"}
                        </td>
                        <td className="py-3 px-3 text-right text-emerald-400 font-semibold">
                          {st.mrr.toFixed(3)}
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
                      className="p-3.5 rounded-xl bg-[#090B10] border border-white/10 space-y-2.5"
                    >
                      <div className="text-xs font-mono font-semibold text-white">
                        {st.mode}
                      </div>
                      <MetricBar
                        label="Context Precision"
                        value={cp}
                        color="bg-amber-400"
                      />
                      <MetricBar
                        label="Context Recall"
                        value={cr}
                        color="bg-emerald-400"
                      />
                      <MetricBar label="MRR" value={mrr} color="bg-sky-400" />
                    </div>
                  );
                })}
              </div>
            </>
          ) : (
            <div className="text-xs text-zinc-500 py-6 text-center">
              No evaluation report found yet.
            </div>
          )}
        </div>

        {/* Tool Distribution & Recent Runs */}
        {telemetry && (
          <div className="grid lg:grid-cols-3 gap-6">
            <div className="rounded-2xl bg-[#10141D] border border-white/10 p-5 space-y-3">
              <h3 className="text-sm font-semibold text-white">
                Autonomous Tool Selection
              </h3>
              {Object.keys(telemetry.tool_counts).length === 0 ? (
                <p className="text-xs text-zinc-500">No runs recorded yet.</p>
              ) : (
                Object.entries(telemetry.tool_counts).map(([tool, count]) => (
                  <div key={tool} className="space-y-1">
                    <div className="flex justify-between text-xs">
                      <span className="font-mono text-zinc-300">{tool}</span>
                      <span className="font-mono text-amber-300">{count}</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-white/5 overflow-hidden">
                      <div
                        className="h-full bg-amber-400 rounded-full"
                        style={{ width: `${(count / maxToolCount) * 100}%` }}
                      />
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="lg:col-span-2 rounded-2xl bg-[#10141D] border border-white/10 p-5 overflow-hidden">
              <h3 className="text-sm font-semibold text-white mb-3">
                Recent Workspace Executions
              </h3>
              {telemetry.recent_runs.length === 0 ? (
                <p className="text-xs text-zinc-500">
                  Start chatting in the Workbench to see live traces here.
                </p>
              ) : (
                <div className="overflow-x-auto max-h-64 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-zinc-500 border-b border-white/10">
                        <th className="py-2 text-left">Mode</th>
                        <th className="py-2 text-left">Tools</th>
                        <th className="py-2 text-right">Latency</th>
                        <th className="py-2 text-right">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/5 font-mono">
                      {telemetry.recent_runs.map((r, i) => (
                        <tr key={i}>
                          <td className="py-2 text-zinc-300">{r.retrieval_mode}</td>
                          <td className="py-2 text-amber-300">
                            {r.tools_used.length > 0
                              ? r.tools_used.join(", ")
                              : "direct_llm"}
                          </td>
                          <td className="py-2 text-right text-zinc-200">
                            {r.latency_seconds}s
                          </td>
                          <td className="py-2 text-right">
                            <span
                              className={
                                r.success ? "text-emerald-400" : "text-red-400"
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
        <span className="text-zinc-400">{label}</span>
        <span className="font-mono text-zinc-200">{value.toFixed(3)}</span>
      </div>
      <div className="h-1.5 rounded-full bg-white/5 overflow-hidden">
        <div
          className={`h-full rounded-full ${color}`}
          style={{ width: `${Math.min(100, Math.max(0, value * 100))}%` }}
        />
      </div>
    </div>
  );
}
