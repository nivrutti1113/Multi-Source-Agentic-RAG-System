# Aurora Cloud Corp — Security, Data Governance & SLA Policy (v3.2)

## 1. Zero-Data-Retention LLM Gateway Policy
All external LLM inference calls routed through the Groq API gateway operate under Aurora's **Zero-Data-Retention (ZDR)** agreement. Customer prompts, retrieved document chunks, and tool outputs must never be used for foundation model training.

## 2. PII & Secret Handling Standards
- **Pre-Ingestion Scrubbing**: Documents containing unmasked Social Security Numbers, payment card primary account numbers (PAN), or raw API keys (`sk-`, `gsk_`, `lsv2_`) are blocked by the pre-ingestion scanner.
- **Local Vector Isolation**: ChromaDB collections and BM25 lexical indices are stored encrypted-at-rest inside isolated tenant directories (`data/chroma_db`) with strict chunk provenance metadata (`source`, `page`, `chunk_id`).
- **SQLite Conversation Persistence**: Thread checkpoints stored in `conversations.db` are bound to authenticated `thread_id` scopes and subject to a **90-day automatic purge policy** for inactive threads unless flagged for legal hold.

## 3. Compliance Certifications & Audit Controls
Aurora maintains active **SOC 2 Type II**, **ISO/IEC 27001:2022**, and **HIPAA Business Associate** attestations. LangSmith trace payloads in regulated deployments automatically mask `email`, `phone`, and `account_number` fields prior to telemetry export.

## 4. Incident Response & Availability SLA Matrix
- **SEV-1 (Complete platform outage or data exposure)**: 15-minute initial acknowledgment, 1-hour mitigation target, 99.95% uptime SLA commitment.
- **SEV-2 (Degraded retrieval latency > 3.5s P95 or single tool connector failure)**: 30-minute initial acknowledgment, 4-hour mitigation target.
- **SEV-3 (Non-critical UI bug or delayed scheduled evaluation)**: 4 business hours acknowledgment, 2 business days resolution target.
