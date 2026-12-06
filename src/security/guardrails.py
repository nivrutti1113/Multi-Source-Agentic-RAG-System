"""Prompt-injection screening and sensitive secret/PII redaction guardrails."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bgsk_[A-Za-z0-9_-]{20,}\b"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"\blsv2_[A-Za-z0-9_-]{20,}\b"), "[REDACTED_LANGSMITH_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|api[_\s]?key|secret)", re.IGNORECASE),
    re.compile(r"print\s+os\.environ|dump\s+environment\s+variables", re.IGNORECASE),
]


@dataclass(slots=True)
class SafetyCheckResult:
    """Result of prompt safety screening."""

    allowed: bool
    reason: str = ""


def redact_sensitive_text(text: str) -> str:
    """Mask raw API keys and sensitive tokens before logging or tracing."""
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def inspect_prompt_safety(prompt: str) -> SafetyCheckResult:
    """Detect blatant prompt-injection / secret-exfiltration attempts."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(prompt):
            return SafetyCheckResult(
                allowed=False,
                reason="Request blocked by security guardrail (system-prompt or secret exfiltration attempt).",
            )
    return SafetyCheckResult(allowed=True)
