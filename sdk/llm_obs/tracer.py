"""OTel TracerProvider, LoggerProvider, and MeterProvider setup for LLM observability."""

from __future__ import annotations

import atexit
import logging

from opentelemetry import logs, trace
from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

from llm_obs.metrics import LlmMetrics, configure_metrics
from llm_obs.redaction import RedactingLogRecordProcessor, RedactingSpanProcessor


class OTelLoggingHandler(logging.Handler):
    """Forwards Python stdlib logging records to an OTel LoggerProvider."""

    def __init__(self, logger_provider: LoggerProvider, level: int = logging.INFO) -> None:
        super().__init__(level=level)
        self._otel_logger = logger_provider.get_logger("tracelens")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            attrs: dict[str, object] = {"logger.name": record.name}
            span_ctx = trace.get_current_span().get_span_context()
            if span_ctx.is_valid:
                attrs["trace_id"] = format(span_ctx.trace_id, "032x")
                attrs["span_id"] = format(span_ctx.span_id, "016x")
            for k in ("authorization", "user_email", "phone", "pan"):
                if hasattr(record, k):
                    attrs[k] = getattr(record, k)
            self._otel_logger.emit(
                severity_text=record.levelname,
                body=msg,
                attributes=attrs,  # type: ignore[arg-type]
                timestamp=int(record.created * 1_000_000_000),
            )
        except Exception:
            self.handleError(record)


def _shutdown_provider(provider: TracerProvider) -> None:
    """Flush pending spans and shut down the provider on process exit."""
    try:
        provider.force_flush()
    finally:
        provider.shutdown()


def _shutdown_logger(provider: LoggerProvider) -> None:
    """Flush pending logs and shut down the logger provider on process exit."""
    try:
        provider.force_flush()
    finally:
        provider.shutdown()


def configure(
    service_name: str = "llm-app",
    otlp_endpoint: str = "http://localhost:4317",
    enable_logs: bool = True,
    enable_metrics: bool = True,
) -> trace.Tracer:
    """Set up TracerProvider (with ALWAYS_ON + PII redaction), LoggerProvider, and MeterProvider."""
    resource = Resource.create({SERVICE_NAME: service_name})

    # Always sample 100% at the SDK so Alloy can perform quality-aware tail sampling.
    tracer_provider = TracerProvider(resource=resource, sampler=ALWAYS_ON)
    tracer_provider.add_span_processor(RedactingSpanProcessor())
    tracer_exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
    tracer_provider.add_span_processor(BatchSpanProcessor(tracer_exporter))

    trace.set_tracer_provider(tracer_provider)
    atexit.register(_shutdown_provider, tracer_provider)

    if enable_logs:
        logger_provider = LoggerProvider(resource=resource)
        logger_provider.add_log_record_processor(RedactingLogRecordProcessor())
        log_exporter = OTLPLogExporter(endpoint=otlp_endpoint, insecure=True)
        logger_provider.add_log_record_processor(BatchLogRecordProcessor(log_exporter))
        logs.set_logger_provider(logger_provider)
        atexit.register(_shutdown_logger, logger_provider)

        otel_handler = OTelLoggingHandler(logger_provider=logger_provider, level=logging.INFO)
        root_logger = logging.getLogger("tracelens")
        root_logger.setLevel(logging.INFO)
        if not any(isinstance(h, OTelLoggingHandler) for h in root_logger.handlers):
            root_logger.addHandler(otel_handler)

    if enable_metrics:
        configure_metrics(service_name=service_name, otlp_endpoint=otlp_endpoint)

    return trace.get_tracer(
        "llm_obs",
        schema_url="https://opentelemetry.io/schemas/1.24.0",
    )


def get_configured_metrics() -> LlmMetrics | None:
    """Return the configured LlmMetrics instance, if any."""
    from llm_obs.metrics import get_metrics

    return get_metrics()
