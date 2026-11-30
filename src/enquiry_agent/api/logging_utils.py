"""PII-safe logging utilities.

Sensitive client fields (addresses, phone numbers, emails) must never appear
in plain text in application logs. Log IDs and field paths instead.
"""

from __future__ import annotations

import logging
import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-().]{6,}\d)(?!\w)")


def redact_text(text: str) -> str:
    """Mask phone numbers and email addresses in free-form log strings."""
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    return masked


class PIISafeFilter(logging.Filter):
    """Logging filter that redacts potential PII patterns from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_text(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def get_logger(name: str, level: str = "INFO") -> logging.Logger:
    """Configure and return a PII-safe logger."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        )
        handler.setFormatter(formatter)
        handler.addFilter(PIISafeFilter())
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    return logger


def safe_log_fields(session_id: str, action: str, fields: list[str] | None = None, **meta: Any) -> str:
    """Format a structured log message referencing only IDs and field paths."""
    parts = [f"session_id={session_id}", f"action={action}"]
    if fields:
        parts.append(f"fields={','.join(fields)}")
    for key, value in meta.items():
        parts.append(f"{key}={redact_text(str(value))}")
    return " ".join(parts)
