import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Multi-Source Agentic RAG Workbench",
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
      <body className="min-h-full bg-[#3C3F47] text-zinc-100 selection:bg-[#090A0E] selection:text-white">
        {children}
      </body>
    </html>
  );
}
