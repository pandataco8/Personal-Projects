"""Last line of defence before any text leaves the machine.

Every outgoing Discord message passes through :func:`redact`. It masks long
digit runs (possible account numbers) and removes strings shaped like
credentials. Callers should never put such data in messages in the first
place; this catches mistakes.
"""

from __future__ import annotations

import re

_REDACTED = "[redacted]"

_SECRET_PATTERNS = [
    # Discord bot tokens: three dot-separated base64url parts.
    re.compile(r"\b[A-Za-z0-9_-]{23,28}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,}\b"),
    # Anthropic / generic "sk-" API keys.
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    # Bearer / OAuth tokens and code= / token= query values.
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"(?i)\b(code|token|access_token|refresh_token|client_secret)=[^\s&]+"),
    # Long opaque hex/base64-ish strings such as Schwab account hashes.
    re.compile(r"\b[A-Za-z0-9]{40,}\b"),
]

# Six or more consecutive digits (amounts are formatted with commas, so they don't match).
_LONG_DIGITS = re.compile(r"(?<![\d.,$])\d{6,}(?![\d,]|\.\d)")


def redact(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_REDACTED, text)
    return _LONG_DIGITS.sub(lambda m: f"****{m.group()[-4:]}", text)
