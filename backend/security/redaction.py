"""Sanitisation for anything shown in logs or the execution panel."""

from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEYS = re.compile(r"(?i)(api[_-]?key|token|secret|password|phone|email|recipient)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\+?\d[\d\s-]{8,}\d")

MAX_STRING = 160
MAX_LIST = 6


def redact_text(text: str) -> str:
    text = EMAIL_RE.sub("[email]", text)
    return PHONE_RE.sub("[phone]", text)


def sanitise_arguments(value: Any, key: str | None = None) -> Any:
    """Redact sensitive fields, mask emails/phones, and shorten long values."""
    if key and SENSITIVE_KEYS.search(key):
        return "[redacted]"
    if isinstance(value, dict):
        return {k: sanitise_arguments(v, k) for k, v in value.items()}
    if isinstance(value, list):
        items = [sanitise_arguments(v) for v in value[:MAX_LIST]]
        if len(value) > MAX_LIST:
            items.append(f"... (+{len(value) - MAX_LIST} more)")
        return items
    if isinstance(value, str):
        value = redact_text(value)
        return value if len(value) <= MAX_STRING else value[:MAX_STRING] + "..."
    return value


def mask_contact(contact: str) -> str:
    """'+91 98765 43210' -> '+91 ******3210'; 'asha.rao@example.com' -> 'a***@example.com'."""
    if not contact:
        return ""
    if "@" in contact:
        user, _, domain = contact.partition("@")
        return f"{user[:1]}***@{domain}"
    digits = re.sub(r"\D", "", contact)
    return f"******{digits[-4:]}" if len(digits) >= 4 else "******"
