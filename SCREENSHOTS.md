# TraceLens — Before / After Screenshot Guide & Verification

## Safety Checklist (Check Every Screenshot Before Submitting)
- [ ] **Time-range picker visible** in the top-right corner (`Last 15 minutes` or `Last 5 minutes`).
- [ ] **No secrets visible**: no `GRAFANA_CLOUD_API_TOKEN`, `glc_...`, `GRAFANA_SERVICE_ACCOUNT_TOKEN`, or `GRAFANA_CLOUD_INSTANCE_ID` in any terminal, URL bar, or browser tab.
- [ ] **No raw PII visible**: Loki and Tempo show `[EMAIL_REDACTED]`, `[PHONE_REDACTED]`, `[PAN_REDACTED]` instead of raw customer data.

## Required Before / After Pairs

| # | Deliverable | Before (`screenshots/before/`) | After (`screenshots/after/`) | Exact Grafana Page & Query | What It Proves |
|---|---|---|---|---|---|
| **01** | Cross-Boundary Trace | `01-trace-waterfall.jpg` | `01-trace-waterfall.jpg` | **Explore -> Tempo -> Search** -> `Service Name = customer-support-demo`, `Span Name = POST /agent` | Before: isolated 1-span trace. After: full connected waterfall (`POST /agent` -> `rag.retrieve` -> `rag.rank` -> `prompt.build` -> `llm.generate` -> `mcp.tool.call.*` -> `mcp.tool.execute.*` -> `response.evaluate`). |
| **02** | PII Redaction in Logs | `02-loki-logs.jpg` | `02-loki-logs.jpg` | **Explore -> Loki -> Code**: `{service_name="customer-support-demo"}` | Before: no logs / raw PII unredacted. After: structured logs correlated with `trace_id`, showing `[EMAIL_REDACTED]`, `[PHONE_REDACTED]`, `[PAN_REDACTED]`. |
| **03** | Dashboard + Metrics + Exemplars | `03-dashboard.jpg` | `03-dashboard.jpg` | **Dashboards -> TraceLens -> TraceLens — LLM & Agent Observability** (click an exemplar dot on **Latency p95/p99 & TTFT**) | Before: only 3 default JVM/RED dashboards. After: RED, TTFT, p95/p99 with exemplars linking to Tempo, tokens, USD/INR cost (`v1` vs `v2`), and silent failures. |
| **04** | Tail Sampling Savings | *(N/A — new Alloy pipeline)* | `04-tail-sampling.png` | **Explore -> Prometheus** or `http://localhost:12345/metrics` (`otelcol_receiver_accepted_spans_total` vs `otelcol_exporter_sent_spans_total` & `otelcol_processor_tail_sampling_count_traces_sampled_total`) | Proves 100% of errors, slow (`>1s`), and `low_quality` traces are kept while healthy traces are sampled at 20% (50% overall span reduction observed in mixed burst). |
| **05** | Silent Failure & Alerts | *(N/A — no alerts existed)* | `05-alerts-firing.png` | **Alerting -> Alert rules** -> expand `TraceLens / tracelens-llm-alerts` | Proves `HTTP 429 Rate Limit Burst`, `Silent Failure / Ungrounded Answer Spike`, `Runaway MCP Tool Retry Loop`, and `Prompt v2 Cost and Quality Regression` fire with noise guards. |
