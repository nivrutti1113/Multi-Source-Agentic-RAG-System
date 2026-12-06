"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BarChart3,
  BookOpen,
  CheckCircle2,
  Cpu,
  CreditCard,
  Database,
  Loader2,
  LogOut,
  MessageSquare,
  PanelRight,
  Paperclip,
  Plus,
  Search,
  Send,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import {
  createThread,
  deleteThread,
  fetchMe,
  fetchThreadMessages,
  getStoredToken,
  listDocuments,
  listThreads,
  pollIngestionJob,
  setStoredToken,
  streamAgentChat,
  uploadDocument,
} from "@/lib/api";
import type {
  ChatMessage,
  DocumentItem,
  LiveToolStep,
  RetrievalMode,
  ThreadSummary,
  UserProfile,
} from "@/lib/types";
import { AuthView } from "./AuthView";
import { BillingPanel } from "./BillingPanel";
import { InspectorDrawer } from "./InspectorDrawer";
import { KnowledgeBasePanel } from "./KnowledgeBasePanel";
import { MarkdownMessage } from "./MarkdownMessage";
import { ObservabilityPanel } from "./ObservabilityPanel";

type ActiveView = "chat" | "docs" | "eval" | "billing";

const STARTER_PROMPTS = [
  {
    title: "Financials + Exact Math",
    badge: "Docs + Calculator",
    prompt:
      "What was Aurora Cloud Corp's FY2025 total revenue, and what percentage came from AUR-RAG-PRO?",
  },
  {
    title: "Multi-Source Equity Check",
    badge: "Docs + Stock + Math",
    prompt:
      "Check NVDA's current stock price and calculate how many NVDA shares equal 10% of Aurora Cloud Corp's FY2025 revenue ($41.28M).",
  },
  {
    title: "Architecture & Retrieval Spec",
    badge: "Hybrid + CRAG",
    prompt:
      "Explain the 3-stage hybrid retrieval pipeline, RRF parameters, and cross-encoder model from our spec.",
  },
  {
    title: "Security & SLA Audit",
    badge: "Policy Docs",
    prompt:
      "What are the SEV-1 incident acknowledgment SLA, compliance certifications, and SQLite retention window?",
  },
];

export function WorkbenchApp() {
  const [booting, setBooting] = useState(true);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [view, setView] = useState<ActiveView>("chat");

  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [threadFilter, setThreadFilter] = useState("");
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [retrievalMode, setRetrievalMode] =
    useState<RetrievalMode>("hybrid_rerank");

  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [statusLabel, setStatusLabel] = useState("");
  const [chatError, setChatError] = useState("");
  const [uploadingInline, setUploadingInline] = useState(false);

  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectedMessage, setInspectedMessage] = useState<ChatMessage | null>(
    null
  );

  const abortRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const quickFileRef = useRef<HTMLInputElement | null>(null);
  const idCounterRef = useRef(0);

  const nextId = (prefix: string) => {
    idCounterRef.current += 1;
    return `${prefix}-${idCounterRef.current}`;
  };

  const loadWorkspaceData = useCallback(async () => {
    const [me, thrList, docsList] = await Promise.all([
      fetchMe(),
      listThreads(),
      listDocuments(),
    ]);
    setUser(me);
    setThreads(thrList);
    setDocuments(docsList);
    if (thrList.length > 0) {
      const firstId = thrList[0].thread_id;
      setActiveThreadId(firstId);
      const hist = await fetchThreadMessages(firstId);
      setMessages(
        hist.messages.map((m, idx) => ({
          id: `${firstId}-${idx}`,
          role: m.role,
          content: m.content,
        }))
      );
    } else {
      setActiveThreadId(null);
      setMessages([]);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const init = async () => {
      const token = getStoredToken();
      if (!token) {
        if (active) setBooting(false);
        return;
      }
      try {
        await loadWorkspaceData();
      } catch {
        setStoredToken(null);
        if (active) setUser(null);
      } finally {
        if (active) setBooting(false);
      }
    };
    void init();
    return () => {
      active = false;
    };
  }, [loadWorkspaceData]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  useEffect(() => {
    if (!user) return;
    const hasPending = documents.some(
      (d) => d.status === "queued" || d.status === "processing"
    );
    if (!hasPending) return;
    const timer = setTimeout(() => {
      listDocuments()
        .then((docsList) => setDocuments(docsList))
        .catch(() => {});
    }, 1500);
    return () => clearTimeout(timer);
  }, [documents, user]);

  async function refreshUserAndDocs() {
    const [me, docsList] = await Promise.all([fetchMe(), listDocuments()]);
    setUser(me);
    setDocuments(docsList);
  }

  async function selectThread(tid: string) {
    setActiveThreadId(tid);
    setChatError("");
    setInspectedMessage(null);
    setView("chat");
    try {
      const hist = await fetchThreadMessages(tid);
      setMessages(
        hist.messages.map((m, idx) => ({
          id: `${tid}-${idx}`,
          role: m.role,
          content: m.content,
        }))
      );
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "Could not load thread history."
      );
    }
  }

  async function handleNewThread() {
    setChatError("");
    setInspectedMessage(null);
    setView("chat");
    try {
      const created = await createThread("New Conversation");
      setThreads((prev) => [created, ...prev]);
      setActiveThreadId(created.thread_id);
      setMessages([]);
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "Could not create thread."
      );
    }
  }

  async function handleDeleteThread(tid: string, e: React.MouseEvent) {
    e.stopPropagation();
    try {
      await deleteThread(tid);
      const remaining = threads.filter((t) => t.thread_id !== tid);
      setThreads(remaining);
      if (activeThreadId === tid) {
        if (remaining.length > 0) {
          await selectThread(remaining[0].thread_id);
        } else {
          setActiveThreadId(null);
          setMessages([]);
        }
      }
    } catch (err) {
      setChatError(
        err instanceof Error ? err.message : "Could not delete thread."
      );
    }
  }

  async function handleSendPrompt(promptText?: string) {
    const query = (promptText ?? input).trim();
    if (!query || streaming) return;

    setChatError("");
    if (!promptText) setInput("");

    const userMsgId = nextId("usr");
    const assistantMsgId = nextId("ast");

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: query },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        live_steps: [],
        isStreaming: true,
      },
    ]);

    setStreaming(true);
    setStatusLabel("Connecting to LangGraph agent...");
    const controller = new AbortController();
    abortRef.current = controller;

    let resolvedThreadId = activeThreadId;

    try {
      await streamAgentChat(
        {
          query,
          thread_id: activeThreadId,
          retrieval_mode: retrievalMode,
        },
        (ev) => {
          if (ev.type === "thread") {
            resolvedThreadId = ev.thread_id;
            setActiveThreadId(ev.thread_id);
          } else if (ev.type === "status") {
            setStatusLabel(ev.message);
          } else if (ev.type === "tool_start") {
            setStatusLabel(`Running ${ev.tool}...`);
            const step: LiveToolStep = {
              id: nextId(ev.tool),
              tool: ev.tool,
              args: ev.args,
              status: "running",
            };
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, live_steps: [...(m.live_steps || []), step] }
                  : m
              )
            );
          } else if (ev.type === "tool_end") {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantMsgId) return m;
                const steps = [...(m.live_steps || [])];
                for (let i = steps.length - 1; i >= 0; i--) {
                  if (steps[i].tool === ev.tool && steps[i].status === "running") {
                    steps[i] = {
                      ...steps[i],
                      status: "done",
                      output_preview: ev.output_preview,
                    };
                    break;
                  }
                }
                return { ...m, live_steps: steps };
              })
            );
          } else if (ev.type === "token") {
            setStatusLabel("Synthesizing grounded response...");
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, content: m.content + ev.content }
                  : m
              )
            );
          } else if (ev.type === "error") {
            setChatError(ev.message);
          } else if (ev.type === "done") {
            const finalMsg: ChatMessage = {
              id: assistantMsgId,
              role: "assistant",
              content: ev.answer,
              tools_used: ev.tools_used,
              tool_calls_detail: ev.tool_calls_detail,
              retrieved_chunks: ev.retrieved_chunks,
              latency_seconds: ev.latency_seconds,
              retrieval_mode: ev.retrieval_mode,
              model_name: ev.model_name,
              isStreaming: false,
            };
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? finalMsg : m))
            );
            setInspectedMessage(finalMsg);
            setStatusLabel("");
          }
        },
        controller.signal
      );

      // Refresh thread list & quota after turn
      const [thrList, me] = await Promise.all([listThreads(), fetchMe()]);
      setThreads(thrList);
      setUser(me);
      if (resolvedThreadId) setActiveThreadId(resolvedThreadId);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setChatError(err instanceof Error ? err.message : "Streaming error.");
      }
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId ? { ...m, isStreaming: false } : m
        )
      );
    } finally {
      setStreaming(false);
      setStatusLabel("");
      abortRef.current = null;
    }
  }

  async function handleQuickUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setChatError("");
    setUploadingInline(true);
    setStatusLabel(`Uploading & indexing ${file.name}...`);
    try {
      const doc = await uploadDocument(file);
      for (let i = 0; i < 30; i++) {
        const job = await pollIngestionJob(doc.job_id);
        if (job.status === "indexed" || job.status === "failed") {
          if (job.status === "failed") {
            setChatError(`Failed to index ${file.name}: ${job.error_message}`);
          }
          break;
        }
        await new Promise((r) => setTimeout(r, 800));
      }
      await refreshUserAndDocs();
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Quick upload failed.");
    } finally {
      setUploadingInline(false);
      setStatusLabel("");
      if (quickFileRef.current) quickFileRef.current.value = "";
    }
  }

  function handleLogout() {
    setStoredToken(null);
    setUser(null);
    setThreads([]);
    setMessages([]);
    setDocuments([]);
    setInspectedMessage(null);
  }

  const filteredThreads = useMemo(() => {
    const q = threadFilter.trim().toLowerCase();
    if (!q) return threads;
    return threads.filter((t) => t.title.toLowerCase().includes(q));
  }, [threads, threadFilter]);

  if (booting) {
    return (
      <div className="min-h-screen bg-[#090B10] flex items-center justify-center text-zinc-400 text-sm gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-amber-400" />
        Loading Aetheris Workbench...
      </div>
    );
  }

  if (!user) {
    return (
      <AuthView
        onAuthenticated={async (authedUser) => {
          setUser(authedUser);
          await loadWorkspaceData();
        }}
      />
    );
  }

  const indexedDocsCount = documents.filter((d) => d.status === "indexed").length;
  const quotaPct = Math.min(
    100,
    Math.round(
      (user.tenant.queries_used / Math.max(1, user.tenant.monthly_query_limit)) *
        100
    )
  );

  return (
    <div className="h-screen w-screen overflow-hidden bg-[#090B10] text-zinc-100 flex">
      {/* LEFT NAVIGATION RAIL */}
      <aside className="w-64 lg:w-72 border-r border-white/10 bg-[#0D1017] flex flex-col shrink-0">
        {/* Workspace Brand & Plan */}
        <div className="p-4 border-b border-white/10 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-amber-400 to-amber-600 flex items-center justify-center text-zinc-950 font-bold text-sm shrink-0">
                A
              </div>
              <div className="min-w-0">
                <div className="text-sm font-semibold text-white truncate">
                  {user.tenant.name}
                </div>
                <div className="text-[11px] text-zinc-500 truncate">
                  Aetheris RAG Workbench
                </div>
              </div>
            </div>
            <span className="px-2 py-0.5 rounded-md bg-amber-500/15 border border-amber-500/25 text-amber-300 text-[10px] font-mono uppercase shrink-0">
              {user.tenant.plan}
            </span>
          </div>

          <div className="space-y-1">
            <div className="flex justify-between text-[11px] text-zinc-400">
              <span>Monthly Queries</span>
              <span className="font-mono">
                {user.tenant.queries_used}/{user.tenant.monthly_query_limit}
              </span>
            </div>
            <div className="h-1.5 rounded-full bg-white/5 overflow-hidden">
              <div
                className="h-full bg-amber-400 rounded-full transition-all"
                style={{ width: `${quotaPct}%` }}
              />
            </div>
          </div>
        </div>

        {/* Navigation Views */}
        <div className="p-2.5 border-b border-white/10 space-y-1">
          <NavButton
            active={view === "chat"}
            icon={<MessageSquare className="w-4 h-4" />}
            label="Agentic Workbench"
            onClick={() => setView("chat")}
          />
          <NavButton
            active={view === "docs"}
            icon={<Database className="w-4 h-4" />}
            label="Knowledge Base"
            badge={`${indexedDocsCount}`}
            onClick={() => setView("docs")}
          />
          <NavButton
            active={view === "eval"}
            icon={<BarChart3 className="w-4 h-4" />}
            label="RAGAS & Telemetry"
            onClick={() => setView("eval")}
          />
          <NavButton
            active={view === "billing"}
            icon={<CreditCard className="w-4 h-4" />}
            label="Plans & Billing"
            onClick={() => setView("billing")}
          />
        </div>

        {/* Retrieval Strategy Switcher */}
        <div className="px-3 py-3 border-b border-white/10 space-y-2">
          <div className="text-[11px] font-medium text-zinc-400 uppercase tracking-wider">
            Retrieval Mode
          </div>
          <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-[#090B10] border border-white/10">
            {(
              [
                ["hybrid_rerank", "Rerank"],
                ["hybrid", "Hybrid"],
                ["similarity", "Dense"],
              ] as const
            ).map(([val, lbl]) => (
              <button
                key={val}
                type="button"
                onClick={() => setRetrievalMode(val)}
                className={`py-1.5 rounded-lg text-[11px] font-medium transition cursor-pointer ${
                  retrievalMode === val
                    ? "bg-amber-500 text-zinc-950 font-semibold"
                    : "text-zinc-400 hover:text-white"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        {/* Persistent SQLite Threads */}
        <div className="flex-1 flex flex-col min-h-0 p-3 space-y-2.5">
          <button
            type="button"
            onClick={handleNewThread}
            className="w-full py-2 px-3 rounded-xl bg-white/[0.06] hover:bg-white/[0.1] border border-white/10 text-xs font-medium text-white flex items-center justify-center gap-1.5 transition cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5 text-amber-400" />
            New Conversation
          </button>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-2.5" />
            <input
              type="text"
              value={threadFilter}
              onChange={(e) => setThreadFilter(e.target.value)}
              placeholder="Search threads..."
              className="w-full pl-8 pr-2.5 py-1.5 rounded-lg bg-[#090B10] border border-white/10 text-xs text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-amber-500/40"
            />
          </div>

          <div className="flex-1 overflow-y-auto space-y-1 pr-0.5">
            {filteredThreads.map((t) => (
              <div
                key={t.thread_id}
                onClick={() => selectThread(t.thread_id)}
                className={`group px-2.5 py-2 rounded-lg text-xs flex items-center justify-between gap-2 cursor-pointer transition ${
                  activeThreadId === t.thread_id && view === "chat"
                    ? "bg-amber-500/15 text-amber-200 border border-amber-500/25"
                    : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200 border border-transparent"
                }`}
              >
                <span className="truncate">{t.title}</span>
                <button
                  type="button"
                  onClick={(e) => handleDeleteThread(t.thread_id, e)}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-red-500/20 hover:text-red-300 transition shrink-0"
                  title="Delete thread"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
        </div>

        {/* User Footer */}
        <div className="p-3 border-t border-white/10 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-xs font-medium text-white truncate">
              {user.full_name}
            </div>
            <div className="text-[11px] text-zinc-500 truncate">
              {user.email}
            </div>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="p-2 rounded-lg text-zinc-400 hover:text-white hover:bg-white/10 transition cursor-pointer"
            title="Sign out"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </aside>

      {/* MAIN CONTENT AREA */}
      {view === "docs" ? (
        <KnowledgeBasePanel
          documents={documents}
          docLimit={user.tenant.monthly_doc_limit}
          onDocumentsChange={refreshUserAndDocs}
        />
      ) : view === "eval" ? (
        <ObservabilityPanel />
      ) : view === "billing" ? (
        <BillingPanel user={user} onUserRefresh={refreshUserAndDocs} />
      ) : (
        <div className="flex-1 flex min-w-0">
          {/* Center Chat Column */}
          <main className="flex-1 flex flex-col min-w-0 bg-[#090B10]">
            {/* Top Bar */}
            <header className="h-14 px-5 border-b border-white/10 flex items-center justify-between gap-3 shrink-0 bg-[#0B0E14]/80 backdrop-blur">
              <div className="flex items-center gap-3 min-w-0">
                <span className="inline-flex items-center gap-1.5 text-xs font-mono px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 whitespace-nowrap shrink-0">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                  Groq GPT-OSS 120B
                </span>
                <button
                  type="button"
                  onClick={() => setView("docs")}
                  className="text-xs text-zinc-400 hover:text-amber-300 inline-flex items-center gap-1.5 cursor-pointer whitespace-nowrap shrink-0"
                >
                  <BookOpen className="w-3.5 h-3.5" />
                  {indexedDocsCount} indexed docs
                </button>
              </div>

              <button
                type="button"
                onClick={() => setInspectorOpen((v) => !v)}
                className={`px-3 py-1.5 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 transition cursor-pointer whitespace-nowrap shrink-0 ${
                  inspectorOpen
                    ? "bg-amber-500/15 border-amber-500/30 text-amber-300"
                    : "bg-white/5 border-white/10 text-zinc-300 hover:text-white"
                }`}
              >
                <PanelRight className="w-3.5 h-3.5" />
                Inspector
              </button>
            </header>

            {/* Messages Scroll Area */}
            <div className="flex-1 overflow-y-auto px-4 sm:px-8 py-6">
              {messages.length === 0 ? (
                <div className="max-w-3xl mx-auto pt-8 lg:pt-14 space-y-8">
                  <div className="text-center space-y-3">
                    <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-amber-500/10 border border-amber-500/25 text-amber-300 text-xs font-medium">
                      <Sparkles className="w-3.5 h-3.5" />
                      Multi-Source Agentic RAG · CRAG + Hybrid Reranking
                    </div>
                    <h1 className="text-2xl sm:text-3xl font-semibold text-white tracking-tight">
                      What should we research or compute?
                    </h1>
                    <p className="text-sm text-zinc-400 max-w-xl mx-auto">
                      Ask across your private PDFs, live web search, Wikipedia,
                      real-time equity quotes, and deterministic math. Every step
                      streams live to the Inspector.
                    </p>
                  </div>

                  <div className="grid sm:grid-cols-2 gap-3.5">
                    {STARTER_PROMPTS.map((sp) => (
                      <button
                        key={sp.title}
                        type="button"
                        onClick={() => handleSendPrompt(sp.prompt)}
                        className="text-left p-4 rounded-2xl bg-[#10141D] hover:bg-[#151B28] border border-white/10 hover:border-amber-500/35 transition group cursor-pointer"
                      >
                        <div className="flex items-center justify-between mb-1.5">
                          <span className="text-sm font-medium text-white group-hover:text-amber-300 transition">
                            {sp.title}
                          </span>
                          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-white/5 text-zinc-400">
                            {sp.badge}
                          </span>
                        </div>
                        <p className="text-xs text-zinc-400 leading-relaxed line-clamp-2">
                          {sp.prompt}
                        </p>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="max-w-3xl mx-auto space-y-6">
                  {messages.map((m) => (
                    <div key={m.id} className="space-y-2">
                      {m.role === "user" ? (
                        <div className="flex justify-end">
                          <div className="max-w-[85%] rounded-2xl bg-[#171C28] border border-white/10 px-4 py-3 text-sm text-white leading-relaxed whitespace-pre-wrap">
                            {m.content}
                          </div>
                        </div>
                      ) : (
                        <div className="flex items-start gap-3.5">
                          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-amber-400 to-amber-600 flex items-center justify-center text-zinc-950 font-bold text-xs shrink-0 mt-1">
                            A
                          </div>
                          <div className="flex-1 min-w-0 space-y-2.5">
                            {/* Live Claude-Code-style Tool Timeline */}
                            {m.isStreaming &&
                              m.live_steps &&
                              m.live_steps.length > 0 && (
                                <div className="flex flex-wrap gap-2">
                                  {m.live_steps.map((step) => (
                                    <div
                                      key={step.id}
                                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#121722] border border-white/10 text-xs font-mono text-zinc-300"
                                    >
                                      {step.status === "running" ? (
                                        <Loader2 className="w-3 h-3 animate-spin text-amber-400" />
                                      ) : (
                                        <CheckCircle2 className="w-3 h-3 text-emerald-400" />
                                      )}
                                      <span className="text-amber-300">
                                        {step.tool}
                                      </span>
                                    </div>
                                  ))}
                                </div>
                              )}

                            {/* Completed Execution Trace Pill */}
                            {!m.isStreaming &&
                              (m.tools_used || m.retrieved_chunks) && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setInspectedMessage(m);
                                    setInspectorOpen(true);
                                  }}
                                  className="inline-flex items-center gap-2 px-3 py-1 rounded-lg bg-[#111622] hover:bg-[#171E2E] border border-white/10 text-xs font-mono text-zinc-300 transition cursor-pointer"
                                >
                                  <Cpu className="w-3.5 h-3.5 text-amber-400" />
                                  <span>
                                    {m.tools_used && m.tools_used.length > 0
                                      ? m.tools_used.join(" → ")
                                      : "direct_llm"}
                                  </span>
                                  {m.retrieved_chunks &&
                                    m.retrieved_chunks.length > 0 && (
                                      <span className="text-sky-300">
                                        · {m.retrieved_chunks.length} chunks
                                      </span>
                                    )}
                                  {m.latency_seconds !== undefined && (
                                    <span className="text-emerald-400">
                                      · {m.latency_seconds.toFixed(2)}s
                                    </span>
                                  )}
                                  <span className="text-zinc-500">
                                    → Inspect
                                  </span>
                                </button>
                              )}

                            {m.content ? (
                              <MarkdownMessage content={m.content} />
                            ) : (
                              m.isStreaming && (
                                <div className="inline-flex items-center gap-2 text-xs text-zinc-400 py-1">
                                  <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" />
                                  {statusLabel || "Thinking..."}
                                </div>
                              )
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                  <div ref={messagesEndRef} />
                </div>
              )}
            </div>

            {/* Bottom Composer */}
            <div className="px-4 sm:px-8 pb-5 pt-2">
              <div className="max-w-3xl mx-auto space-y-2">
                {chatError && (
                  <div className="px-3.5 py-2 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-300">
                    {chatError}
                  </div>
                )}

                <div className="rounded-2xl bg-[#10141D] border border-white/15 focus-within:border-amber-500/50 transition p-3 shadow-xl">
                  <textarea
                    rows={2}
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        void handleSendPrompt();
                      }
                    }}
                    placeholder="Ask across your uploaded PDFs, web search, Wikipedia, stock prices, or math..."
                    className="w-full bg-transparent text-sm text-white placeholder:text-zinc-500 resize-none focus:outline-none leading-relaxed"
                  />

                  <div className="flex items-center justify-between pt-2 border-t border-white/5">
                    <div className="flex items-center gap-2">
                      <input
                        ref={quickFileRef}
                        type="file"
                        accept=".pdf,.md,.txt,.csv"
                        className="hidden"
                        onChange={handleQuickUpload}
                      />
                      <button
                        type="button"
                        disabled={uploadingInline}
                        onClick={() => quickFileRef.current?.click()}
                        className="px-2.5 py-1 rounded-lg bg-white/5 hover:bg-white/10 text-xs text-zinc-300 inline-flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50"
                        title="Upload PDF/MD/TXT/CSV to this workspace"
                      >
                        {uploadingInline ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" />
                        ) : (
                          <Paperclip className="w-3.5 h-3.5 text-amber-400" />
                        )}
                        {uploadingInline ? "Indexing..." : "Attach Doc"}
                      </button>

                      <span className="text-[11px] font-mono text-zinc-500 hidden sm:inline">
                        mode: {retrievalMode}
                      </span>
                    </div>

                    {streaming ? (
                      <button
                        type="button"
                        onClick={() => abortRef.current?.abort()}
                        className="px-3 py-1.5 rounded-xl bg-red-500/20 hover:bg-red-500/30 border border-red-500/30 text-xs font-medium text-red-200 inline-flex items-center gap-1.5 cursor-pointer"
                      >
                        <Square className="w-3 h-3 fill-current" />
                        Stop
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={!input.trim()}
                        onClick={() => handleSendPrompt()}
                        className="px-3.5 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-40 text-zinc-950 font-semibold text-xs inline-flex items-center gap-1.5 transition cursor-pointer"
                      >
                        Send
                        <Send className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </main>

          {/* RIGHT INSPECTOR DRAWER */}
          {inspectorOpen && (
            <InspectorDrawer
              message={inspectedMessage}
              onClose={() => setInspectorOpen(false)}
            />
          )}
        </div>
      )}
    </div>
  );
}

function NavButton({
  active,
  icon,
  label,
  badge,
  onClick,
}: {
  active: boolean;
  icon: React.ReactNode;
  label: string;
  badge?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full px-3 py-2 rounded-xl text-xs font-medium flex items-center justify-between transition cursor-pointer ${
        active
          ? "bg-white/[0.08] text-white border border-white/10"
          : "text-zinc-400 hover:text-white hover:bg-white/[0.04] border border-transparent"
      }`}
    >
      <span className="flex items-center gap-2.5">
        <span className={active ? "text-amber-400" : "text-zinc-500"}>
          {icon}
        </span>
        {label}
      </span>
      {badge !== undefined && (
        <span className="px-1.5 py-0.5 rounded-md bg-white/5 text-[10px] font-mono text-zinc-400">
          {badge}
        </span>
      )}
    </button>
  );
}
