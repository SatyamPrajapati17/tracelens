"""PII and secret redaction for OpenTelemetry spans, events, exceptions, and logs."""

from __future__ import annotations

import re
from typing import Any

from opentelemetry.context import Context
from opentelemetry.sdk.logs import LogRecordProcessor, ReadWriteLogRecord
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_PHONE_RE = re.compile(
    r"(?:\+91[\s-]?)?[6-9]\d{9}\b|\+\d{1,3}[\s-]?\d{3}[\s-]?\d{3}[\s-]?\d{4}\b"
)
_API_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|glc_[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{20,})\b"
)
_BEARER_RE = re.compile(r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")

_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(authorization|api[_-]?key|token|secret|password|cookie|x-api-key)"
)


def redact_text(value: str) -> str:
    """Redact emails, phone numbers, PANs, API keys, and auth tokens from text."""
    if not value:
        return value
    text = _BEARER_RE.sub("[AUTH_REDACTED]", value)
    text = _API_KEY_RE.sub("[API_KEY_REDACTED]", text)
    text = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)
    text = _PAN_RE.sub("[PAN_REDACTED]", text)
    text = _PHONE_RE.sub("[PHONE_REDACTED]", text)
    return text


def redact_value(key: str, value: Any) -> Any:
    """Redact a single attribute value, masking sensitive keys unconditionally."""
    if _SENSITIVE_KEY_RE.search(key):
        return "[AUTH_REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, (list, tuple)):
        return type(value)(redact_value(key, item) for item in value)
    return value


class RedactingSpanProcessor(SpanProcessor):
    """Sanitizes span attributes and events before export."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        return None

    def on_end(self, span: ReadableSpan) -> None:
        attrs = getattr(span, "_attributes", None)
        if attrs is not None:
            target = getattr(attrs, "_dict", attrs)
            for k in list(target.keys()):
                target[k] = redact_value(k, target[k])

        events = getattr(span, "_events", None)
        if events:
            for ev in events:
                ev_attrs = getattr(ev, "_attributes", None)
                if ev_attrs is not None:
                    ev_target = getattr(ev_attrs, "_dict", ev_attrs)
                    for k in list(ev_target.keys()):
                        ev_target[k] = redact_value(k, ev_target[k])

    def shutdown(self, timeout_millis: int = 30000) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class RedactingLogRecordProcessor(LogRecordProcessor):
    """Sanitizes log body and attributes before export."""

    def on_emit(self, log_record: ReadWriteLogRecord) -> None:
        record = log_record.log_record
        if isinstance(record.body, str):
            record.body = redact_text(record.body)
        if record.attributes:
            cleaned = {
                k: redact_value(k, v) for k, v in record.attributes.items()
            }
            record.attributes = cleaned

    def shutdown(self, timeout_millis: int = 30000) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True
