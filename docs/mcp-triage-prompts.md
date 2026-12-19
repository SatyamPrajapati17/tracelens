# TraceLens — Live Mystery-Fault Triage Script (`mcp-grafana`)

## Setup (`mcp-grafana` with Local Grafana)

1. Local Grafana runs at `http://localhost:3000` with a read-only (`Viewer`) service account `tracelens-mcp` (token stored in `.env` as `GRAFANA_SERVICE_ACCOUNT_TOKEN`).
2. Configure your MCP client (e.g. Antigravity / Claude Desktop) with:
   ```json
   {
     "mcpServers": {
       "grafana": {
         "command": "docker",
         "args": [
           "run", "--rm", "-i",
           "-e", "GRAFANA_URL=http://host.docker.internal:3000",
           "-e", "GRAFANA_SERVICE_ACCOUNT_TOKEN",
           "mcp/grafana"
         ],
         "env": {
           "GRAFANA_SERVICE_ACCOUNT_TOKEN": "<from .env>"
         }
       }
     }
   }
   ```
   *(If running `mcp-grafana` natively on the host, set `GRAFANA_URL=http://localhost:3000`.)*

## Live Judge Demo Prompts

Use these prompts in order when a judge triggers a mystery fault:

1. **Detect firing alerts & error spikes (Prometheus + Alerting):**
   > "List all firing or pending Grafana alert rules, and query Prometheus for `sum by (route, error_type) (increase(llm_obs_errors_total[5m]))` and `sum by (route, failure_type, prompt_version) (increase(llm_obs_silent_failures_total[5m]))` over the last 5 minutes."

2. **Drill into latency & cost drift (Prometheus):**
   > "Compare `llm_obs_request_duration_seconds` p95, `llm_obs_ttft_seconds` p95, and `llm_obs_cost_usd_USD_total` by `prompt_version` (`v1` vs `v2`) over the last 10 minutes."

3. **Pull correlated logs without PII leaks (Loki):**
   > "Query Loki `{service_name="customer-support-demo"}` for the last 5 minutes, filter for `failures!=none` or `429`, and confirm no raw emails, phone numbers, or PANs appear."

4. **Inspect the root-cause trace waterfall (Tempo):**
   > "Search Tempo for traces from `customer-support-demo` in the last 5 minutes with duration > 1s or `llm_obs.low_quality=true`, fetch the trace waterfall, and identify which stage (`rag.retrieve`, `llm.generate`, `mcp.tool.call.*`, or `response.evaluate`) caused the fault."
