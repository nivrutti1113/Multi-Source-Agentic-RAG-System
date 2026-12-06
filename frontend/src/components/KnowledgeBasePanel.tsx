"use client";

import React, { useRef, useState } from "react";
import {
  CheckCircle2,
  Database,
  FileText,
  Loader2,
  Sparkles,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import {
  deleteDocument,
  pollIngestionJob,
  seedSampleDocuments,
  uploadDocument,
} from "@/lib/api";
import type { DocumentItem } from "@/lib/types";

interface KnowledgeBasePanelProps {
  documents: DocumentItem[];
  onDocumentsChange: () => Promise<void>;
}

export function KnowledgeBasePanel({
  documents,
  onDocumentsChange,
}: KnowledgeBasePanelProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [error, setError] = useState("");

  async function handleFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    setError("");
    setUploading(true);
    try {
      const files = Array.from(fileList);
      const jobs: string[] = [];
      for (const f of files) {
        setStatusMessage(`Uploading ${f.name}...`);
        const doc = await uploadDocument(f);
        jobs.push(doc.job_id);
      }
      await onDocumentsChange();

      setStatusMessage("Extracting PDF tables & indexing parent-child chunks...");
      for (const jobId of jobs) {
        for (let attempt = 0; attempt < 30; attempt++) {
          const job = await pollIngestionJob(jobId);
          if (job.status === "indexed" || job.status === "failed") {
            if (job.status === "failed") {
              setError(`${job.filename}: ${job.error_message || "Ingestion failed"}`);
            }
            break;
          }
          await new Promise((r) => setTimeout(r, 800));
        }
      }
      await onDocumentsChange();
      setStatusMessage(`Indexed ${files.length} document(s) cleanly.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleDelete(docId: string) {
    setError("");
    try {
      await deleteDocument(docId);
      await onDocumentsChange();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete document.");
    }
  }

  async function handleSeedSamples() {
    setError("");
    setUploading(true);
    setStatusMessage("Loading 3 sample enterprise documents...");
    try {
      await seedSampleDocuments();
      await onDocumentsChange();
      setStatusMessage("Sample documents ready.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to seed samples.");
    } finally {
      setUploading(false);
    }
  }

  const totalChunks = documents.reduce((acc, d) => acc + (d.chunk_count || 0), 0);

  return (
    <div className="flex-1 overflow-y-auto p-6 lg:p-10 bg-[#050608]">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">Knowledge Base</h1>
            <p className="text-sm text-zinc-400 mt-1">
              PDFs are parsed with <code className="text-zinc-200">pdfplumber</code>{" "}
              table extraction and indexed with parent-child chunks into ChromaDB +
              BM25.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <span className="px-3 py-1.5 rounded-xl bg-[#12141A] border border-zinc-800 text-xs text-zinc-300 font-mono">
              {documents.length} files · {totalChunks} chunks
            </span>
            {documents.length === 0 && (
              <button
                type="button"
                onClick={handleSeedSamples}
                disabled={uploading}
                className="px-3.5 py-2 rounded-xl bg-zinc-900 hover:bg-zinc-800 border border-zinc-700 text-xs font-medium text-zinc-200 inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Load Sample Docs
              </button>
            )}
          </div>
        </div>

        {/* Drag & Drop Uploader */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            handleFiles(e.dataTransfer.files);
          }}
          onClick={() => fileInputRef.current?.click()}
          className={`rounded-2xl border-2 border-dashed p-10 text-center cursor-pointer transition ${
            dragging
              ? "border-zinc-300 bg-zinc-900/80"
              : "border-zinc-800 bg-[#0A0B0F] hover:border-zinc-600 hover:bg-[#101218]"
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.md,.txt,.csv"
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
          <div className="w-12 h-12 rounded-2xl bg-zinc-900 border border-zinc-800 flex items-center justify-center mx-auto mb-3">
            {uploading ? (
              <Loader2 className="w-6 h-6 text-zinc-200 animate-spin" />
            ) : (
              <UploadCloud className="w-6 h-6 text-zinc-300" />
            )}
          </div>
          <div className="text-sm font-medium text-zinc-100">
            Drop PDF, Markdown, TXT, or CSV files here — or click to browse
          </div>
          <p className="text-xs text-zinc-500 mt-1">
            Table-aware PDF extraction · Background chunking & dual Chroma + BM25 indexing
          </p>
          {statusMessage && (
            <div className="mt-3 text-xs text-zinc-300 font-mono">
              {statusMessage}
            </div>
          )}
        </div>

        {error && (
          <div className="p-3.5 rounded-xl bg-red-950/40 border border-red-800/50 text-xs text-red-300">
            {error}
          </div>
        )}

        {/* Indexed Documents Table */}
        <div className="rounded-2xl bg-[#0A0B0F] border border-zinc-800/80 overflow-hidden">
          <div className="px-5 py-3.5 border-b border-zinc-800/80 flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-medium text-white">
              <Database className="w-4 h-4 text-zinc-400" />
              Indexed Documents
            </div>
            <span className="text-xs text-zinc-500">ChromaDB + BM25Okapi</span>
          </div>

          {documents.length === 0 ? (
            <div className="p-10 text-center text-sm text-zinc-500">
              No documents uploaded yet. Upload your company PDF above.
            </div>
          ) : (
            <div className="divide-y divide-zinc-800/60">
              {documents.map((doc) => (
                <div
                  key={doc.id}
                  className="px-5 py-3.5 flex items-center justify-between gap-4 hover:bg-zinc-900/40 transition"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-xl bg-zinc-900 border border-zinc-800 flex items-center justify-center shrink-0">
                      <FileText className="w-4 h-4 text-zinc-300" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-zinc-100 truncate">
                        {doc.filename}
                      </div>
                      <div className="text-xs text-zinc-500 font-mono">
                        {(doc.file_size / 1024).toFixed(1)} KB · {doc.chunk_count}{" "}
                        chunks
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    {doc.status === "indexed" ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-zinc-900 text-zinc-200 border border-zinc-700 text-xs">
                        <CheckCircle2 className="w-3.5 h-3.5 text-zinc-300" />
                        indexed
                      </span>
                    ) : doc.status === "failed" ? (
                      <span
                        title={doc.error_message}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-red-950/40 text-red-300 border border-red-800/50 text-xs"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        failed
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-zinc-900 text-zinc-300 border border-zinc-700 text-xs">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        {doc.status}
                      </span>
                    )}

                    <button
                      type="button"
                      onClick={() => handleDelete(doc.id)}
                      className="p-2 rounded-lg text-zinc-500 hover:text-red-400 hover:bg-zinc-900 transition cursor-pointer"
                      title="Delete document"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
