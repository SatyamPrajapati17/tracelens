"""OTel span attribute name constants.

GenAI semantic conventions (spec: opentelemetry.io/docs/specs/semconv/gen-ai/)
plus custom llm_obs.* attributes for cost and retrieved context.
"""

# --- GenAI semantic conventions ---
GEN_AI_PROVIDER_NAME = "gen_ai.provider.name"
GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
GEN_AI_REQUEST_TEMPERATURE = "gen_ai.request.temperature"
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"

# --- Custom llm_obs attributes ---
LLM_OBS_COST_USD = "llm_obs.cost_usd"
LLM_OBS_COST_INR = "llm_obs.cost_inr"
LLM_OBS_ROUTE = "llm_obs.route"
LLM_OBS_PROMPT = "llm_obs.prompt"
LLM_OBS_COMPLETION = "llm_obs.completion"
LLM_OBS_RETRIEVED_CONTEXT = "llm_obs.retrieved_context"
LLM_OBS_LATENCY_MS = "llm_obs.latency_ms"
LLM_OBS_TTFT_MS = "llm_obs.ttft_ms"
LLM_OBS_PROMPT_VERSION = "llm_obs.prompt_version"
LLM_OBS_QUALITY_SCORE = "llm_obs.quality_score"
LLM_OBS_LOW_QUALITY = "llm_obs.low_quality"
LLM_OBS_SILENT_FAILURE = "llm_obs.silent_failure"
