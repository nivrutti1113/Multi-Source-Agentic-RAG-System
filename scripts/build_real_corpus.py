"""Build a 300-document real-world corpus (arXiv papers, SEC EDGAR filings, and public technical docs)."""

from __future__ import annotations

import argparse
import html
import re
import sys
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rich.console import Console

DEFAULT_CORPUS_DIR = PROJECT_ROOT / "data" / "documents"

SEC_HEADERS = {
    "User-Agent": "MultiSourceAgenticRAG-Benchmark/1.0 (research@example.org)",
    "Accept-Encoding": "gzip, deflate",
}

ARXIV_QUERIES: list[tuple[str, str, int]] = [
    ("cs_IR", "cat:cs.IR AND (retrieval OR ranking OR bm25 OR rag OR dense)", 40),
    ("cs_CL", "cat:cs.CL AND (language model OR evaluation OR hallucination OR reasoning)", 40),
    ("cs_LG", "cat:cs.LG AND (transformer OR embedding OR agent OR benchmark)", 40),
]

# 30 major public companies with official 10-digit SEC CIKs
SEC_COMPANIES: list[tuple[str, str, str]] = [
    ("AAPL", "Apple Inc.", "0000320193"),
    ("MSFT", "Microsoft Corporation", "0000789019"),
    ("NVDA", "NVIDIA Corporation", "0001045810"),
    ("GOOGL", "Alphabet Inc.", "0001652044"),
    ("AMZN", "Amazon.com, Inc.", "0001018724"),
    ("META", "Meta Platforms, Inc.", "0001326801"),
    ("TSLA", "Tesla, Inc.", "0001318605"),
    ("AMD", "Advanced Micro Devices, Inc.", "0000002488"),
    ("INTC", "Intel Corporation", "0000050863"),
    ("CRM", "Salesforce, Inc.", "0001108524"),
    ("ORCL", "Oracle Corporation", "0001341439"),
    ("ADBE", "Adobe Inc.", "0000796343"),
    ("IBM", "International Business Machines Corp.", "0000051143"),
    ("JPM", "JPMorgan Chase & Co.", "0000019617"),
    ("V", "Visa Inc.", "0001403161"),
    ("MA", "Mastercard Incorporated", "0001141391"),
    ("LLY", "Eli Lilly and Company", "0000059478"),
    ("PFE", "Pfizer Inc.", "0000078003"),
    ("WMT", "Walmart Inc.", "0000104169"),
    ("COST", "Costco Wholesale Corporation", "0000909832"),
    ("NFLX", "Netflix, Inc.", "0001065280"),
    ("PLTR", "Palantir Technologies Inc.", "0001321655"),
    ("SNOW", "Snowflake Inc.", "0001640147"),
    ("CRWD", "CrowdStrike Holdings, Inc.", "0001535527"),
    ("NOW", "ServiceNow, Inc.", "0001373715"),
    ("AVGO", "Broadcom Inc.", "0001730168"),
    ("QCOM", "QUALCOMM Incorporated", "0000804328"),
    ("CSCO", "Cisco Systems, Inc.", "0000858877"),
    ("UBER", "Uber Technologies, Inc.", "0001543151"),
    ("PYPL", "PayPal Holdings, Inc.", "0001633917"),
]

IETF_RFCS: list[tuple[int, str]] = [
    (9110, "HTTP Semantics"),
    (9111, "HTTP Caching"),
    (9112, "HTTP/1.1"),
    (9113, "HTTP/2"),
    (7519, "JSON Web Token (JWT)"),
    (7515, "JSON Web Signature (JWS)"),
    (6749, "The OAuth 2.0 Authorization Framework"),
    (7636, "Proof Key for Code Exchange (PKCE)"),
    (8446, "The Transport Layer Security (TLS) Protocol Version 1.3"),
    (8259, "The JavaScript Object Notation (JSON) Data Interchange Format"),
    (9562, "Universally Unique IDentifiers (UUIDs)"),
    (6455, "The WebSocket Protocol"),
    (5280, "Internet X.509 Public Key Infrastructure Certificate"),
    (7517, "JSON Web Key (JWK)"),
    (8615, "Well-Known Uniform Resource Identifiers (URIs)"),
]

WIKI_TOPICS: list[str] = [
    "Information retrieval",
    "Okapi BM25",
    "Tf-idf",
    "Vector space model",
    "Retrieval-augmented generation",
    "Sentence embedding",
    "BERT (language model)",
    "Transformer (deep learning architecture)",
    "Attention (machine learning)",
    "Cosine similarity",
    "Hierarchical navigable small world",
    "Locality-sensitive hashing",
    "Inverted index",
    "Cross-encoder",
    "Precision and recall",
    "Discounted cumulative gain",
    "Mean reciprocal rank",
    "Natural language processing",
    "Large language model",
    "Hallucination (artificial intelligence)",
    "Prompt engineering",
    "Reinforcement learning from human feedback",
    "Low-rank adaptation",
    "Quantization (signal processing)",
    "Knowledge graph",
    "Semantic search",
    "Question answering",
    "Multi-agent system",
    "LangChain",
    "PostgreSQL",
    "SQLite",
    "Redis",
    "FastAPI",
    "Representational state transfer",
    "Server-sent events",
    "WebSocket",
    "JSON Web Token",
    "OAuth",
    "Transport Layer Security",
    "Public key infrastructure",
    "Role-based access control",
    "Zero trust security model",
    "Multi-tenancy",
    "Rate limiting",
    "Token bucket",
    "Write-ahead logging",
    "ACID",
    "CAP theorem",
    "Microservices",
    "Docker (software)",
    "Kubernetes",
    "Form 10-K",
    "Form 10-Q",
    "Form 8-K",
    "Generally Accepted Accounting Principles (United States)",
    "International Financial Reporting Standards",
    "Earnings before interest, taxes, depreciation, and amortization",
    "Free cash flow",
    "Annual recurring revenue",
    "Net promoter score",
    "Securities and Exchange Commission",
    "EDGAR",
    "XBRL",
    "Sarbanes-Oxley Act",
    "SOC 2",
    "ISO/IEC 27001",
    "General Data Protection Regulation",
    "Personally identifiable information",
    "Prompt injection",
    "Differential privacy",
    "OpenTelemetry",
    "Distributed tracing",
    "Grafana",
    "Prometheus (software)",
    "Apache Lucene",
]


class _CleanTextHTMLParser(HTMLParser):
    """Extract readable text from SEC EDGAR HTML while ignoring script, style, and hidden XBRL headers."""

    _SKIP_TAGS = {"script", "style", "ix:header", "ix:hidden", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS or t.startswith("ix:header") or t.startswith("ix:hidden"):
            self._skip_depth += 1
        elif t in {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "br", "table"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS or t.startswith("ix:header") or t.startswith("ix:hidden"):
            self._skip_depth = max(0, self._skip_depth - 1)
        elif t in {"td", "th"}:
            self._chunks.append(" | ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            cleaned = " ".join(data.split())
            if cleaned:
                self._chunks.append(cleaned + " ")

    def text(self) -> str:
        raw = "".join(self._chunks)
        lines = [line.strip() for line in raw.splitlines()]
        non_empty = [line for line in lines if line and len(line) > 1]
        return "\n".join(non_empty)


def _safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")[:120]


def fetch_arxiv_papers(out_dir: Path, force: bool, console: Console) -> int:
    """Fetch 120 real arXiv papers across IR, NLP, and ML categories."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    written = 0
    seen_ids: set[str] = set()

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for label, query, max_results in ARXIV_QUERIES:
            resp = client.get(
                "https://export.arxiv.org/api/query",
                params={
                    "search_query": query,
                    "start": 0,
                    "max_results": max_results + 10,
                    "sortBy": "relevance",
                    "sortOrder": "descending",
                },
            )
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            cat_count = 0
            for entry in root.findall("atom:entry", ns):
                if cat_count >= max_results:
                    break
                id_url = (entry.findtext("atom:id", "", ns) or "").strip()
                arxiv_id = id_url.rsplit("/", 1)[-1]
                base_id = arxiv_id.split("v")[0]
                if not base_id or base_id in seen_ids:
                    continue
                seen_ids.add(base_id)

                title = " ".join((entry.findtext("atom:title", "", ns) or "").split())
                summary = " ".join((entry.findtext("atom:summary", "", ns) or "").split())
                published = (entry.findtext("atom:published", "", ns) or "")[:10]
                authors = [
                    " ".join((a.findtext("atom:name", "", ns) or "").split())
                    for a in entry.findall("atom:author", ns)
                ]
                categories = [
                    c.attrib.get("term", "")
                    for c in entry.findall("atom:category", ns)
                    if c.attrib.get("term")
                ]
                if not title or not summary:
                    continue

                fname = f"arxiv_{_safe_filename(base_id)}.md"
                target = out_dir / fname
                if force or not target.exists():
                    content = (
                        f"# {title}\n\n"
                        f"- **Source Type**: arXiv Preprint\n"
                        f"- **arXiv ID**: `{arxiv_id}`\n"
                        f"- **Published**: {published}\n"
                        f"- **Categories**: {', '.join(categories)}\n"
                        f"- **Authors**: {', '.join(authors[:8])}\n"
                        f"- **URL**: {id_url}\n\n"
                        f"## Abstract\n\n{summary}\n"
                    )
                    target.write_text(content, encoding="utf-8")
                written += 1
                cat_count += 1
            console.print(f"[cyan]arXiv {label}:[/cyan] {cat_count} papers ready")
            time.sleep(1.0)
    return written


def _extract_sec_text(raw_html: str, max_chars: int = 6500) -> str:
    parser = _CleanTextHTMLParser()
    parser.feed(raw_html[:350_000])
    parser.close()
    text = html.unescape(parser.text())
    # Skip boilerplate leading XBRL schema lines if any remain
    text = re.sub(r"http://fasb\.org/\S+|http://xbrl\.sec\.gov/\S+", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]


def fetch_sec_filings(out_dir: Path, force: bool, console: Console, target_total: int = 90) -> int:
    """Fetch 90 real SEC EDGAR filings (10-K, 10-Q, 8-K) across 30 public companies."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    target_forms = ("10-K", "10-Q", "8-K")

    with httpx.Client(headers=SEC_HEADERS, timeout=30.0, follow_redirects=True) as client:
        for ticker, company_name, cik in SEC_COMPANIES:
            if written >= target_total:
                break
            sub_url = f"https://data.sec.gov/submissions/CIK{cik}.json"
            try:
                sub_resp = client.get(sub_url)
                sub_resp.raise_for_status()
                sub_data: dict[str, Any] = sub_resp.json()
            except Exception as exc:
                console.print(f"[yellow]SEC skip {ticker}:[/yellow] {exc}")
                continue

            recent = sub_data.get("filings", {}).get("recent", {})
            forms = recent.get("form", [])
            dates = recent.get("filingDate", [])
            accessions = recent.get("accessionNumber", [])
            primary_docs = recent.get("primaryDocument", [])
            items_list = recent.get("items", [])
            sic_desc = sub_data.get("sicDescription", "")

            picked_per_form: dict[str, int] = {}
            for idx, form in enumerate(forms):
                if form not in target_forms:
                    continue
                if picked_per_form.get(form, 0) >= 1:
                    continue
                acc = accessions[idx]
                f_date = dates[idx]
                p_doc = primary_docs[idx]
                if not p_doc or not acc:
                    continue

                fname = f"sec_{ticker}_{_safe_filename(form)}_{f_date}_{_safe_filename(acc)}.md"
                target = out_dir / fname
                if not force and target.exists():
                    picked_per_form[form] = 1
                    written += 1
                    if len(picked_per_form) == len(target_forms):
                        break
                    continue

                acc_nodash = acc.replace("-", "")
                cik_int = str(int(cik))
                doc_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{p_doc}"
                try:
                    time.sleep(0.18)
                    doc_resp = client.get(doc_url)
                    doc_resp.raise_for_status()
                    excerpt = _extract_sec_text(doc_resp.text, max_chars=6500)
                except Exception as exc:
                    console.print(f"[yellow]SEC doc fetch failed {ticker} {form}:[/yellow] {exc}")
                    continue

                if len(excerpt) < 250:
                    continue

                item_codes = items_list[idx] if idx < len(items_list) else []
                item_str = ", ".join(str(x) for x in item_codes) if isinstance(item_codes, list) else str(item_codes or "")
                content = (
                    f"# {company_name} ({ticker}) — SEC Form {form}\n\n"
                    f"- **Source Type**: SEC EDGAR Filing\n"
                    f"- **Company**: {company_name}\n"
                    f"- **Ticker**: `{ticker}`\n"
                    f"- **CIK**: `{cik}`\n"
                    f"- **SIC Industry**: {sic_desc}\n"
                    f"- **Form**: `{form}`\n"
                    f"- **Filing Date**: {f_date}\n"
                    f"- **Accession Number**: `{acc}`\n"
                    f"- **Reported Items**: {item_str or 'N/A'}\n"
                    f"- **SEC Archive URL**: {doc_url}\n\n"
                    f"## Filing Excerpt\n\n{excerpt}\n"
                )
                target.write_text(content, encoding="utf-8")
                picked_per_form[form] = 1
                written += 1
                if len(picked_per_form) == len(target_forms) or written >= target_total:
                    break

            time.sleep(0.18)

    console.print(f"[cyan]SEC EDGAR filings:[/cyan] {written} filings ready")
    return written


def fetch_public_docs(out_dir: Path, force: bool, console: Console) -> int:
    """Fetch 90 real public technical/standards docs (75 Wikipedia articles + 15 IETF RFCs)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0

    with httpx.Client(
        headers={"User-Agent": "MultiSourceAgenticRAG-Benchmark/1.0"},
        timeout=30.0,
        follow_redirects=True,
    ) as client:
        # 1. IETF RFCs
        rfc_count = 0
        for rfc_num, rfc_title in IETF_RFCS:
            fname = f"rfc_{rfc_num}_{_safe_filename(rfc_title)}.md"
            target = out_dir / fname
            if not force and target.exists():
                rfc_count += 1
                written += 1
                continue
            url = f"https://www.rfc-editor.org/rfc/rfc{rfc_num}.txt"
            try:
                resp = client.get(url)
                resp.raise_for_status()
                # Strip page footers/headers and keep first ~6000 chars (abstract + intro + core spec)
                lines = [
                    ln
                    for ln in resp.text.splitlines()
                    if not ln.strip().startswith("[Page ") and "\x0c" not in ln
                ]
                excerpt = "\n".join(lines).strip()[:6000]
                content = (
                    f"# IETF RFC {rfc_num}: {rfc_title}\n\n"
                    f"- **Source Type**: IETF RFC Standard\n"
                    f"- **RFC Number**: `RFC {rfc_num}`\n"
                    f"- **URL**: {url}\n\n"
                    f"## Specification Excerpt\n\n{excerpt}\n"
                )
                target.write_text(content, encoding="utf-8")
                rfc_count += 1
                written += 1
            except Exception as exc:
                console.print(f"[yellow]RFC {rfc_num} failed:[/yellow] {exc}")

        console.print(f"[cyan]IETF RFCs:[/cyan] {rfc_count} documents ready")

        # 2. Wikipedia technical & finance articles (one-by-one since prop=extracts returns 1 full extract per call)
        wiki_count = 0
        for topic in WIKI_TOPICS:
            safe_topic = _safe_filename(topic.replace(" ", "_"))
            # Check if any file already matches or fetch cleanly
            try:
                resp = client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "explaintext": "1",
                        "exchars": "5500",
                        "titles": topic,
                        "format": "json",
                        "redirects": "1",
                    },
                )
                resp.raise_for_status()
                pages = resp.json().get("query", {}).get("pages", {})
                for page in pages.values():
                    if "missing" in page:
                        continue
                    title = page.get("title", "").strip()
                    extract = (page.get("extract") or "").strip()
                    if not title or len(extract) < 200:
                        continue
                    fname = f"wiki_{_safe_filename(title)}.md"
                    target = out_dir / fname
                    if force or not target.exists():
                        wiki_url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
                        content = (
                            f"# {title}\n\n"
                            f"- **Source Type**: Public Technical Documentation (Wikipedia)\n"
                            f"- **Topic**: {title}\n"
                            f"- **URL**: {wiki_url}\n\n"
                            f"## Overview\n\n{extract}\n"
                        )
                        target.write_text(content, encoding="utf-8")
                    wiki_count += 1
                    written += 1
            except Exception as exc:
                console.print(f"[yellow]Wiki skip {safe_topic}:[/yellow] {exc}")
            time.sleep(0.05)

        console.print(f"[cyan]Wikipedia technical docs:[/cyan] {wiki_count} documents ready")

    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build a 200-500 real-document corpus (arXiv, SEC filings, public docs)."
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default=str(DEFAULT_CORPUS_DIR),
        help="Target corpus root directory (defaults to data/documents).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download and overwrite existing generated corpus files.",
    )
    args = parser.parse_args()

    console = Console()
    root = Path(args.out_dir)
    root.mkdir(parents=True, exist_ok=True)

    console.print(f"[bold cyan]Building real corpus in:[/bold cyan] {root}")
    n_arxiv = fetch_arxiv_papers(root / "arxiv", force=args.force, console=console)
    n_sec = fetch_sec_filings(root / "sec_filings", force=args.force, console=console, target_total=90)
    n_pub = fetch_public_docs(root / "public_docs", force=args.force, console=console)
    total_generated = n_arxiv + n_sec + n_pub
    total_all = sum(1 for p in root.rglob("*") if p.is_file())
    console.print(
        f"[bold green]Corpus build complete![/bold green] "
        f"arXiv={n_arxiv}, SEC={n_sec}, PublicDocs={n_pub} | "
        f"Generated={total_generated}, Total files in {root.name}/={total_all}"
    )


if __name__ == "__main__":
    main()
