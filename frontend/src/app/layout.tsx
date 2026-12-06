import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Aetheris — Multi-Source Agentic RAG Workbench",
  description:
    "Autonomous LangGraph + Groq GPT-OSS 120B agentic RAG workspace with hybrid ChromaDB+BM25+Cross-Encoder retrieval, CRAG, SQLite memory, and RAGAS telemetry.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark h-full antialiased">
      <body className="min-h-full bg-[#090B10] text-zinc-100 selection:bg-amber-500/30 selection:text-amber-200">
        {children}
      </body>
    </html>
  );
}
