"""Remove personal data and secrets from text before the model or the trace sees it (D9).

Covers emails, phone numbers written in common forms, Anthropic-style API keys, and any exact
secret value we pass in (the loaded API key). Plain digit runs are left alone on purpose:
questions about trips are full of counts, IDs and dates. Names are not detected (limitation).
"""

from __future__ import annotations

import re

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
API_KEY = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}")
# +country code numbers, or (555) 123-4567 / 555-123-4567 / 555.123.4567 / 555 123 4567.
PHONE = re.compile(
    r"(?<![\w+])(?:\+\d[\d\s().-]{7,}\d"
    r"|(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4})(?![\w-])"
)

_PATTERNS = (("api_key", API_KEY), ("email", EMAIL), ("phone", PHONE))


def redact(text: str, secrets: tuple[str, ...] = ()) -> tuple[str, dict[str, int]]:
    """Return the cleaned text and how many items of each kind were removed."""
    counts: dict[str, int] = {}
    for secret in secrets:
        if secret and secret in text:
            counts["secret"] = counts.get("secret", 0) + text.count(secret)
            text = text.replace(secret, "[REDACTED_SECRET]")
    for kind, pattern in _PATTERNS:
        text, n = pattern.subn(f"[REDACTED_{kind.upper()}]", text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text, counts


def redact_obj(obj, secrets: tuple[str, ...] = ()):
    """Apply redact() to every string inside dicts, lists and tuples."""
    if isinstance(obj, str):
        return redact(obj, secrets)[0]
    if isinstance(obj, dict):
        return {k: redact_obj(v, secrets) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v, secrets) for v in obj]
    return obj
