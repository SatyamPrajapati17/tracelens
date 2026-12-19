"""Bounded-cardinality OpenTelemetry metrics with exemplar support."""

from __future__ import annotations

import atexit
from dataclasses import dataclass

from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource


@dataclass(frozen=True)
class LlmMetrics:
    """Bounded-cardinality metric instruments for LLM observability."""

    requests_total: metrics.Counter
    errors_total: metrics.Counter
    request_duration_seconds: metrics.Histogram
    ttft_seconds: metrics.Histogram
    tokens_total: metrics.Counter
    cost_usd_total: metrics.Counter
    cost_inr_total: metrics.Counter
    silent_failures_total: metrics.Counter
    mcp_calls_total: metrics.Counter


_METRICS: LlmMetrics | None = None


def configure_metrics(
    service_name: str = "llm-app",
    otlp_endpoint: str = "http://localhost:4317",
    export_interval_millis: int = 5000,
) -> LlmMetrics:
    """Configure global MeterProvider with OTLP gRPC export and return LlmMetrics."""
    global _METRICS

    resource = Resource.create({SERVICE_NAME: service_name})
    exporter = OTLPMetricExporter(endpoint=otlp_endpoint, insecure=True)
    reader = PeriodicExportingMetricReader(
        exporter, export_interval_millis=export_interval_millis
    )
    provider = MeterProvider(resource=resource, metric_readers=[reader])
    metrics.set_meter_provider(provider)
    atexit.register(provider.shutdown)

    meter = metrics.get_meter("llm_obs", "0.1.0")
    _METRICS = LlmMetrics(
        requests_total=meter.create_counter(
            "llm_obs_requests_total",
            unit="1",
            description="Total LLM API requests",
        ),
        errors_total=meter.create_counter(
            "llm_obs_errors_total",
            unit="1",
            description="Total LLM API errors",
        ),
        request_duration_seconds=meter.create_histogram(
            "llm_obs_request_duration_seconds",
            unit="s",
            description="End-to-end request duration in seconds",
        ),
        ttft_seconds=meter.create_histogram(
            "llm_obs_ttft_seconds",
            unit="s",
            description="Time to first token in seconds",
        ),
        tokens_total=meter.create_counter(
            "llm_obs_tokens_total",
            unit="1",
            description="Token consumption by type",
        ),
        cost_usd_total=meter.create_counter(
            "llm_obs_cost_usd_total",
            unit="USD",
            description="Estimated inference cost in USD",
        ),
        cost_inr_total=meter.create_counter(
            "llm_obs_cost_inr_total",
            unit="INR",
            description="Estimated inference cost in INR",
        ),
        silent_failures_total=meter.create_counter(
            "llm_obs_silent_failures_total",
            unit="1",
            description="Detected silent failures and quality regressions",
        ),
        mcp_calls_total=meter.create_counter(
            "llm_obs_mcp_calls_total",
            unit="1",
            description="MCP tool invocations",
        ),
    )
    return _METRICS


def get_metrics() -> LlmMetrics | None:
    """Return configured LlmMetrics if initialized."""
    return _METRICS
