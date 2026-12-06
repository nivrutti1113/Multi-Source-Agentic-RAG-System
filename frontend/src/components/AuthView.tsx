"use client";

import React, { useState } from "react";
import {
  ArrowRight,
  Cpu,
  Database,
  Layers,
  Lock,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { loginWorkspace, registerWorkspace, setStoredToken } from "@/lib/api";
import type { UserProfile } from "@/lib/types";

interface AuthViewProps {
  onAuthenticated: (user: UserProfile) => void;
}

export function AuthView({ onAuthenticated }: AuthViewProps) {
  const [mode, setMode] = useState<"register" | "login">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("Aetheris AI Lab");
  const [seedSamples, setSeedSamples] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res =
        mode === "register"
          ? await registerWorkspace({
              email,
              password,
              full_name: fullName || email.split("@")[0] || "Engineer",
              workspace_name: workspaceName || "My AI Workspace",
              seed_sample_docs: seedSamples,
            })
          : await loginWorkspace({ email, password });

      setStoredToken(res.access_token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#090B10] text-zinc-100 flex flex-col lg:flex-row">
      {/* Left Brand & Architecture Showcase */}
      <div className="lg:w-1/2 p-8 lg:p-14 flex flex-col justify-between border-b lg:border-b-0 lg:border-r border-white/10 bg-gradient-to-br from-[#0D111A] via-[#090B10] to-[#121016]">
        <div>
          <div className="inline-flex items-center gap-2.5 px-3 py-1.5 rounded-full bg-amber-500/10 border border-amber-500/25 text-amber-300 text-xs font-medium tracking-wide">
            <Sparkles className="w-3.5 h-3.5" />
            AETHERIS WORKBENCH · LANGGRAPH + GROQ GPT-OSS 120B
          </div>
          <h1 className="mt-6 text-3xl lg:text-4xl font-semibold tracking-tight text-white leading-tight">
            Multi-Source Agentic RAG,{" "}
            <span className="text-amber-400">built like an IDE.</span>
          </h1>
          <p className="mt-4 text-zinc-400 text-base max-w-xl leading-relaxed">
            Autonomous tool routing across tenant-isolated PDFs, live web,
            Wikipedia, equity markets, and AST-safe math—backed by ChromaDB +
            BM25 + Cross-Encoder reranking, Corrective RAG, and LangSmith traces.
          </p>

          <div className="mt-10 grid sm:grid-cols-2 gap-4 max-w-xl">
            <div className="p-4 rounded-xl bg-white/[0.03] border border-white/10">
              <Layers className="w-5 h-5 text-amber-400 mb-2" />
              <div className="text-sm font-medium text-white">
                Table-Aware Hybrid Retrieval
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                pdfplumber table parsing + parent-child chunking + RRF &
                Cross-Encoder reranking.
              </p>
            </div>
            <div className="p-4 rounded-xl bg-white/[0.03] border border-white/10">
              <Cpu className="w-5 h-5 text-emerald-400 mb-2" />
              <div className="text-sm font-medium text-white">
                Live Tool Execution Trace
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                Watch every tool call, chunk score, and token stream live in a
                split inspector drawer.
              </p>
            </div>
            <div className="p-4 rounded-xl bg-white/[0.03] border border-white/10">
              <Database className="w-5 h-5 text-sky-400 mb-2" />
              <div className="text-sm font-medium text-white">
                Strict Tenant Isolation
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                JWT-authenticated workspaces with scoped ChromaDB/BM25 namespaces
                and SQLite checkpoints.
              </p>
            </div>
            <div className="p-4 rounded-xl bg-white/[0.03] border border-white/10">
              <ShieldCheck className="w-5 h-5 text-violet-400 mb-2" />
              <div className="text-sm font-medium text-white">
                CRAG + Guardrails + RAGAS
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                Automatic query rewriting on weak hits, PII redaction, and
                3-stage RAGAS benchmarking.
              </p>
            </div>
          </div>
        </div>

        <div className="mt-10 flex items-center gap-4 text-xs text-zinc-500">
          <span className="inline-flex items-center gap-1.5">
            <Lock className="w-3.5 h-3.5 text-emerald-500" />
            bcrypt + HS256 JWT
          </span>
          <span>·</span>
          <span>SSE Token Streaming</span>
          <span>·</span>
          <span>FastAPI + Next.js</span>
        </div>
      </div>

      {/* Right Auth Card */}
      <div className="lg:w-1/2 p-8 lg:p-14 flex items-center justify-center">
        <div className="w-full max-w-md rounded-2xl bg-[#10141D] border border-white/10 p-7 shadow-2xl">
          <div className="flex rounded-xl bg-[#090B10] p-1 border border-white/10 mb-6">
            <button
              type="button"
              onClick={() => {
                setMode("register");
                setError("");
              }}
              className={`flex-1 py-2 text-sm font-medium rounded-lg transition ${
                mode === "register"
                  ? "bg-amber-500 text-zinc-950 shadow"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Create Workspace
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError("");
              }}
              className={`flex-1 py-2 text-sm font-medium rounded-lg transition ${
                mode === "login"
                  ? "bg-amber-500 text-zinc-950 shadow"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Sign In
            </button>
          </div>

          <h2 className="text-xl font-semibold text-white">
            {mode === "register"
              ? "Launch your isolated RAG workspace"
              : "Welcome back to your workspace"}
          </h2>
          <p className="text-sm text-zinc-400 mt-1">
            {mode === "register"
              ? "Your documents, SQLite chat threads, and usage metrics stay scoped to your tenant."
              : "Sign in with your workspace email and password."}
          </p>

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            {mode === "register" && (
              <>
                <div>
                  <label className="block text-xs font-medium text-zinc-400 mb-1.5">
                    Full Name
                  </label>
                  <input
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Nivrutti"
                    className="w-full px-3.5 py-2.5 rounded-xl bg-[#090B10] border border-white/10 text-sm text-white placeholder:text-zinc-600 focus:outline-none focus:border-amber-500/60"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-400 mb-1.5">
                    Workspace / Company Name
                  </label>
                  <input
                    type="text"
                    required
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    placeholder="KITE Robotics AI"
                    className="w-full px-3.5 py-2.5 rounded-xl bg-[#090B10] border border-white/10 text-sm text-white placeholder:text-zinc-600 focus:outline-none focus:border-amber-500/60"
                  />
                </div>
              </>
            )}

            <div>
              <label className="block text-xs font-medium text-zinc-400 mb-1.5">
                Email Address
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[#090B10] border border-white/10 text-sm text-white placeholder:text-zinc-600 focus:outline-none focus:border-amber-500/60"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-400 mb-1.5">
                Password
              </label>
              <input
                type="password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Min 6 characters"
                className="w-full px-3.5 py-2.5 rounded-xl bg-[#090B10] border border-white/10 text-sm text-white placeholder:text-zinc-600 focus:outline-none focus:border-amber-500/60"
              />
            </div>

            {mode === "register" && (
              <label className="flex items-start gap-2.5 pt-1 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={seedSamples}
                  onChange={(e) => setSeedSamples(e.target.checked)}
                  className="mt-0.5 rounded border-white/20 bg-[#090B10] text-amber-500 focus:ring-amber-500"
                />
                <span className="text-xs text-zinc-400">
                  Pre-load 3 sample enterprise documents (Aurora Q4 Financials,
                  RAG Spec, Security SLA) so I can test immediately.
                </span>
              </label>
            )}

            {error && (
              <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-300">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 px-4 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-zinc-950 font-semibold text-sm flex items-center justify-center gap-2 transition cursor-pointer"
            >
              {loading
                ? "Initializing Workspace..."
                : mode === "register"
                  ? "Create Workspace & Enter"
                  : "Sign In to Workspace"}
              <ArrowRight className="w-4 h-4" />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
