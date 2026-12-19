"""Automated PII and secret leak tests for RedactingSpanProcessor and RedactingLogRecordProcessor."""

from __future__ import annotations

import logging

from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from llm_obs.redaction import (
    RedactingLogRecordProcessor,
    RedactingSpanProcessor,
    redact_text,
)
from llm_obs.tracer import OTelLoggingHandler

RAW_EMAIL = "riya.patel@example.com"
RAW_PHONE = "+91-9876543210"
RAW_PAN = "ABCDE1234F"
RAW_API_KEY = "sk-test1234567890abcdef"
RAW_AUTH = "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"


def test_redact_text_masks_all_pii_and_secrets() -> None:
    sample = (
        f"email={RAW_EMAIL} phone={RAW_PHONE} pan={RAW_PAN} "
        f"key={RAW_API_KEY} auth={RAW_AUTH}"
    )
    cleaned = redact_text(sample)

    for raw in (RAW_EMAIL, RAW_PHONE, RAW_PAN, RAW_API_KEY, RAW_AUTH):
        assert raw not in cleaned

    assert "[EMAIL_REDACTED]" in cleaned
    assert "[PHONE_REDACTED]" in cleaned
    assert "[PAN_REDACTED]" in cleaned
    assert "[API_KEY_REDACTED]" in cleaned
    assert "[AUTH_REDACTED]" in cleaned


def test_span_processor_redacts_attributes_events_and_exceptions() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(RedactingSpanProcessor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    tracer = provider.get_tracer("test-redaction")
    with tracer.start_as_current_span("pii.test") as span:
        span.set_attribute("user.contact", f"{RAW_EMAIL} {RAW_PHONE} {RAW_PAN}")
        span.set_attribute("http.request.header.authorization", RAW_AUTH)
        span.add_event("customer_lookup", {"pan": RAW_PAN, "email": RAW_EMAIL})
        span.record_exception(ValueError(f"Failed for {RAW_EMAIL} key={RAW_API_KEY}"))

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    s = spans[0]
    blob = str(s.attributes) + str([e.attributes for e in s.events])
    for raw in (RAW_EMAIL, RAW_PHONE, RAW_PAN, RAW_API_KEY, RAW_AUTH):
        assert raw not in blob
    assert s.attributes["http.request.header.authorization"] == "[AUTH_REDACTED]"


def test_log_processor_redacts_body_and_attributes() -> None:
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(RedactingLogRecordProcessor())
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))

    logger = logging.getLogger("test.pii.logger")
    logger.setLevel(logging.INFO)
    logger.addHandler(OTelLoggingHandler(logger_provider=provider, level=logging.INFO))

    logger.info(
        "Request from %s phone=%s pan=%s",
        RAW_EMAIL,
        RAW_PHONE,
        RAW_PAN,
        extra={"authorization": RAW_AUTH},
    )

    logs = exporter.get_finished_logs()
    assert len(logs) == 1
    rec = logs[0].log_record
    body_str = str(rec.body)
    attrs_str = str(rec.attributes)
    for raw in (RAW_EMAIL, RAW_PHONE, RAW_PAN, RAW_AUTH):
        assert raw not in body_str
        assert raw not in attrs_str
    assert "[EMAIL_REDACTED]" in body_str
    assert "[PHONE_REDACTED]" in body_str
    assert "[PAN_REDACTED]" in body_str
