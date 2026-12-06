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
    <div className="flex-1 overflow-y-auto p-6 lg:p-10 bg-[#3C3F47]">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-white">Knowledge Base</h1>
            <p className="text-sm text-zinc-200 mt-1">
              PDFs are parsed with <code className="text-white">pdfplumber</code>{" "}
              table extraction and indexed with parent-child chunks into ChromaDB +
              BM25.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <span className="px-3 py-1.5 rounded-xl bg-[#090A0E] border border-zinc-500/40 text-xs text-zinc-100 font-mono">
              {documents.length} files · {totalChunks} chunks
            </span>
            {documents.length === 0 && (
              <button
                type="button"
                onClick={handleSeedSamples}
                disabled={uploading}
                className="px-3.5 py-2 rounded-xl bg-[#090A0E] hover:bg-black border border-zinc-600/50 text-xs font-medium text-white inline-flex items-center gap-1.5 cursor-pointer"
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
              ? "border-[#090A0E] bg-[#464A54]"
              : "border-zinc-500/60 bg-[#32353C] hover:border-zinc-300 hover:bg-[#444852]"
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
          <div className="w-12 h-12 rounded-2xl bg-[#090A0E] border border-zinc-600/50 flex items-center justify-center mx-auto mb-3">
            {uploading ? (
              <Loader2 className="w-6 h-6 text-zinc-100 animate-spin" />
            ) : (
              <UploadCloud className="w-6 h-6 text-zinc-100" />
            )}
          </div>
          <div className="text-sm font-medium text-white">
            Drop PDF, Markdown, TXT, or CSV files here — or click to browse
          </div>
          <p className="text-xs text-zinc-300 mt-1">
            Table-aware PDF extraction · Background chunking & dual Chroma + BM25 indexing
          </p>
          {statusMessage && (
            <div className="mt-3 text-xs text-zinc-100 font-mono">
              {statusMessage}
            </div>
          )}
        </div>

        {error && (
          <div className="p-3.5 rounded-xl bg-red-950/60 border border-red-700/60 text-xs text-red-200">
            {error}
          </div>
        )}

        {/* Indexed Documents Table */}
        <div className="rounded-2xl bg-[#32353C] border border-zinc-500/40 overflow-hidden">
          <div className="px-5 py-3.5 border-b border-zinc-600/60 flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-medium text-white">
              <Database className="w-4 h-4 text-zinc-200" />
              Indexed Documents
            </div>
            <span className="text-xs text-zinc-300">ChromaDB + BM25Okapi</span>
          </div>

          {documents.length === 0 ? (
            <div className="p-10 text-center text-sm text-zinc-300">
              No documents uploaded yet. Upload your company PDF above.
            </div>
          ) : (
            <div className="divide-y divide-zinc-600/50">
              {documents.map((doc) => (
                <div
                  key={doc.id}
                  className="px-5 py-3.5 flex items-center justify-between gap-4 hover:bg-[#444852]/70 transition"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-xl bg-[#090A0E] border border-zinc-600/50 flex items-center justify-center shrink-0">
                      <FileText className="w-4 h-4 text-zinc-200" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-white truncate">
                        {doc.filename}
                      </div>
                      <div className="text-xs text-zinc-300 font-mono">
                        {(doc.file_size / 1024).toFixed(1)} KB · {doc.chunk_count}{" "}
                        chunks
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-3 shrink-0">
                    {doc.status === "indexed" ? (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#090A0E] text-zinc-100 border border-zinc-600/50 text-xs">
                        <CheckCircle2 className="w-3.5 h-3.5 text-zinc-200" />
                        indexed
                      </span>
                    ) : doc.status === "failed" ? (
                      <span
                        title={doc.error_message}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-red-950/60 text-red-200 border border-red-700/60 text-xs"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        failed
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#090A0E] text-zinc-200 border border-zinc-600/50 text-xs">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        {doc.status}
                      </span>
                    )}

                    <button
                      type="button"
                      onClick={() => handleDelete(doc.id)}
                      className="p-2 rounded-lg text-zinc-300 hover:text-red-300 hover:bg-[#090A0E] transition cursor-pointer"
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
