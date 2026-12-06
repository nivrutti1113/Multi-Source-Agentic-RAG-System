"use client";

import React, { useState } from "react";
import {
  Activity,
  ChevronRight,
  Cpu,
  FileText,
  Terminal,
  X,
} from "lucide-react";
import type { ChatMessage } from "@/lib/types";

interface InspectorDrawerProps {
  message: ChatMessage | null;
  onClose: () => void;
}

export function InspectorDrawer({ message, onClose }: InspectorDrawerProps) {
  const [tab, setTab] = useState<"tools" | "evidence">("tools");

  if (!message) {
    return (
      <aside className="fixed inset-y-0 right-0 z-40 xl:static xl:z-auto w-80 xl:w-96 shrink-0 border-l border-zinc-600/60 bg-[#32353C] shadow-2xl xl:shadow-none flex flex-col justify-center items-center p-6 text-center">
        <button
          type="button"
          onClick={onClose}
          className="xl:hidden absolute right-3 top-3 p-1.5 rounded-lg hover:bg-zinc-600 text-zinc-300 hover:text-white transition"
        >
          <X className="w-4 h-4" />
        </button>
        <div className="w-11 h-11 rounded-xl bg-[#090A0E] border border-zinc-600/60 flex items-center justify-center mb-3">
          <Terminal className="w-5 h-5 text-zinc-200" />
        </div>
        <div className="text-sm font-medium text-zinc-100">
          Execution & Evidence Inspector
        </div>
        <p className="text-xs text-zinc-300 mt-1.5 max-w-xs leading-relaxed">
          Click any assistant turn&apos;s trace pill to inspect autonomous tool
          calls, JSON arguments, and Cross-Encoder chunk scores.
        </p>
      </aside>
    );
  }

  const tools = message.tool_calls_detail || [];
  const chunks = message.retrieved_chunks || [];

  return (
    <aside className="fixed inset-y-0 right-0 z-40 xl:static xl:z-auto w-80 xl:w-96 shrink-0 border-l border-zinc-600/60 bg-[#32353C] shadow-2xl xl:shadow-none flex flex-col h-full overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3.5 border-b border-zinc-600/60 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-zinc-200" />
          <span className="text-sm font-semibold text-white">Trace Inspector</span>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-1 rounded-lg hover:bg-zinc-600/60 text-zinc-300 hover:text-white transition"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Run Metadata Pills */}
      <div className="px-4 py-2.5 border-b border-zinc-600/60 flex flex-wrap gap-2 text-[11px]">
        <span className="px-2 py-0.5 rounded-md bg-[#090A0E] text-zinc-100 border border-zinc-600/50 font-mono">
          {message.retrieval_mode || "hybrid_rerank"}
        </span>
        {message.latency_seconds !== undefined && (
          <span className="px-2 py-0.5 rounded-md bg-[#444852] text-zinc-100 border border-zinc-500/40 font-mono">
            {message.latency_seconds.toFixed(2)}s
          </span>
        )}
        {message.model_name && (
          <span className="px-2 py-0.5 rounded-md bg-[#444852] text-zinc-200 border border-zinc-500/40 font-mono truncate max-w-[160px]">
            {message.model_name}
          </span>
        )}
      </div>

      {/* Sub-tabs */}
      <div className="px-4 pt-3 flex gap-3 border-b border-zinc-600/60">
        <button
          type="button"
          onClick={() => setTab("tools")}
          className={`pb-2.5 text-xs font-medium border-b-2 transition flex items-center gap-1.5 cursor-pointer ${
            tab === "tools"
              ? "border-[#090A0E] text-white"
              : "border-transparent text-zinc-300 hover:text-white"
          }`}
        >
          <Cpu className="w-3.5 h-3.5" />
          Tool Waterfall ({tools.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("evidence")}
          className={`pb-2.5 text-xs font-medium border-b-2 transition flex items-center gap-1.5 cursor-pointer ${
            tab === "evidence"
              ? "border-[#090A0E] text-white"
              : "border-transparent text-zinc-300 hover:text-white"
          }`}
        >
          <FileText className="w-3.5 h-3.5" />
          Retrieved Chunks ({chunks.length})
        </button>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {tab === "tools" ? (
          tools.length === 0 ? (
            <div className="text-xs text-zinc-300 py-8 text-center">
              Direct LLM response (no external tools required).
            </div>
          ) : (
            tools.map((tc, idx) => (
              <div
                key={`${tc.tool_name}-${idx}`}
                className="rounded-xl bg-[#444852] border border-zinc-500/40 p-3 space-y-2"
              >
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 text-xs font-mono font-semibold text-white">
                    <ChevronRight className="w-3.5 h-3.5 text-zinc-300" />
                    {tc.tool_name}
                  </span>
                  <span className="text-[10px] text-zinc-300 font-mono">#{idx + 1}</span>
                </div>
                <div className="text-[11px] font-mono bg-[#2A2D33] border border-zinc-600/60 rounded-lg p-2 text-zinc-100 overflow-x-auto">
                  {JSON.stringify(tc.args, null, 2)}
                </div>
                {tc.output_preview && (
                  <div className="text-[11px] text-zinc-200 bg-[#2A2D33] rounded-lg p-2 max-h-36 overflow-y-auto whitespace-pre-wrap font-mono border border-zinc-600/60">
                    {tc.output_preview}
                  </div>
                )}
              </div>
            ))
          )
        ) : chunks.length === 0 ? (
          <div className="text-xs text-zinc-300 py-8 text-center">
            No document chunks retrieved in this turn.
          </div>
        ) : (
          chunks.map((c, idx) => (
            <div
              key={`${c.chunk_id}-${idx}`}
              className="rounded-xl bg-[#444852] border border-zinc-500/40 p-3 space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-white truncate">
                  {c.source}
                </span>
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#090A0E] text-zinc-200 shrink-0">
                  p.{c.page}
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5 text-[10px] font-mono">
                {c.dense_score !== null && (
                  <span className="px-1.5 py-0.5 rounded bg-[#32353C] border border-zinc-500/40 text-zinc-100">
                    dense {c.dense_score.toFixed(3)}
                  </span>
                )}
                {c.sparse_score !== null && (
                  <span className="px-1.5 py-0.5 rounded bg-[#32353C] border border-zinc-500/40 text-zinc-100">
                    bm25 {c.sparse_score.toFixed(2)}
                  </span>
                )}
                {c.rrf_score !== null && (
                  <span className="px-1.5 py-0.5 rounded bg-[#32353C] border border-zinc-500/40 text-zinc-100">
                    rrf {c.rrf_score.toFixed(4)}
                  </span>
                )}
                {c.rerank_score !== null && (
                  <span className="px-1.5 py-0.5 rounded bg-[#090A0E] text-white font-semibold border border-zinc-500/40">
                    rerank {c.rerank_score.toFixed(3)}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-zinc-100 leading-relaxed whitespace-pre-wrap max-h-40 overflow-y-auto bg-[#2F3239] p-2.5 rounded-lg border border-zinc-600/50">
                {c.content}
              </p>
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
