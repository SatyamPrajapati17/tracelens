from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel, Field

from llm_obs import attributes as attrs
from llm_obs import compute_cost, compute_cost_inr, configure, get_metrics

from .mcp_tools import router as mcp_router

# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

LLM_MODE = os.getenv("LLM_MODE", "mock").lower()
MCP_BASE_URL = os.getenv("MCP_BASE_URL", "http://127.0.0.1:8000")
OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "http://localhost:4317")

ACTIVE_CHAOS_PROFILE: str | None = None

tracer = trace.get_tracer("customer-support-demo")
logger = logging.getLogger("tracelens.api")


# ---------------------------------------------------------
# Customer Support Knowledge Base
# ---------------------------------------------------------

KNOWLEDGE_BASE = [
    {
        "id": "refund-policy",
        "title": "Refund Policy",
        "content": (
            "Customers can request a refund within 30 days of purchase. "
            "Refund requests must include the order ID. Approved refunds "
            "are returned to the original payment method within 5-7 business days."
        ),
    },
    {
        "id": "billing-sla",
        "title": "Billing Support SLA",
        "content": (
            "Billing queries receive an initial response within 24 business "
            "hours. Duplicate charges and failed payments are treated as "
            "high-priority billing incidents."
        ),
    },
    {
        "id": "pricing-tiers",
        "title": "Pricing Tiers",
        "content": (
            "Basic costs $19 per month and includes 1 user. Pro costs "
            "$49 per month and includes 5 users. Enterprise pricing is "
            "custom and includes dedicated support."
        ),
    },
    {
        "id": "ticket-escalation",
        "title": "Ticket Escalation",
        "content": (
            "Customers can request escalation when an issue remains "
            "unresolved after the initial support response. Critical "
            "account access and payment issues should be marked urgent."
        ),
    },
]


# ---------------------------------------------------------
# Request and response models
# ---------------------------------------------------------


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    prompt_version: str = "v1"
    user_id: str = "demo-user"
    session_id: str = "demo-session"
    email: str = "alex@example.com"
    phone: str = "+91-9876543210"
    pan: str = "ABCDE1234F"


class AgentRequest(AskRequest):
    customer_email: str | None = None
    issue: str = "Customer needs help with a billing question"


class ChaosRequest(BaseModel):
    profile: str | None = None


VALID_CHAOS_PROFILES = {
    None,
    "slow_rag",
    "poor_retrieval",
    "rate_limit",
    "mcp_retry_loop",
    "silent_bad",
    "v2_regression",
}


def fake_embedding(text: str, dimensions: int = 128) -> list[float]:
    """Generate a deterministic local embedding for offline retrieval."""
    vector = [0.0] * dimensions

    for word in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        value = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += value

    magnitude = sum(value * value for value in vector) ** 0.5
    if magnitude:
        vector = [value / magnitude for value in vector]

    return vector


def cosine_similarity(vector_a: list[float], vector_b: list[float]) -> float:
    """Calculate cosine similarity between two vectors."""
    return sum(a * b for a, b in zip(vector_a, vector_b))


# ---------------------------------------------------------
# Pipeline stage 1: Retrieve
# ---------------------------------------------------------


async def retrieve(question: str) -> list[dict[str, str]]:
    """Retrieve relevant customer-support documents."""
    t0 = time.perf_counter()
    with tracer.start_as_current_span("rag.retrieve") as span:
        if ACTIVE_CHAOS_PROFILE == "slow_rag":
            await asyncio.sleep(2.1)

        if ACTIVE_CHAOS_PROFILE == "poor_retrieval":
            docs = [
                {
                    "id": "irrelevant-document",
                    "title": "Unrelated Information",
                    "content": "The weather forecast is sunny today.",
                    "_score": 0.02,
                }
            ]
            span.set_attribute("rag.retrieved_count", len(docs))
            span.set_attribute("rag.top_score", 0.02)
            span.set_attribute("rag.poor_retrieval", True)
            span.set_attribute(
                attrs.LLM_OBS_LATENCY_MS, int((time.perf_counter() - t0) * 1000)
            )
            return docs

        question_vector = fake_embedding(question)
        scored_documents = []

        for document in KNOWLEDGE_BASE:
            document_text = f"{document['title']} {document['content']}"
            document_vector = fake_embedding(document_text)
            score = cosine_similarity(question_vector, document_vector)
            scored_documents.append((score, document))

        scored_documents.sort(key=lambda item: item[0], reverse=True)
        selected = [
            {**document, "_score": round(score, 4)}
            for score, document in scored_documents[:2]
            if score > 0
        ]
        top_score = float(selected[0]["_score"]) if selected else 0.0
        span.set_attribute("rag.retrieved_count", len(selected))
        span.set_attribute("rag.top_score", top_score)
        span.set_attribute("rag.poor_retrieval", len(selected) == 0 or top_score < 0.1)
        span.set_attribute(
            attrs.LLM_OBS_LATENCY_MS, int((time.perf_counter() - t0) * 1000)
        )
        return selected


# ---------------------------------------------------------
# Pipeline stage 1b: Rank
# ---------------------------------------------------------


def rank_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank retrieved documents by similarity score."""
    with tracer.start_as_current_span("rag.rank") as span:
        ranked = sorted(
            documents,
            key=lambda d: float(d.get("_score", 0.5)),
            reverse=True,
        )
        span.set_attribute("rag.ranked_count", len(ranked))
        return ranked


# ---------------------------------------------------------
# Pipeline stage 2: Construct prompt
# ---------------------------------------------------------


def construct_prompt(
    question: str,
    documents: list[dict[str, str]],
    prompt_version: str = "v1",
) -> str:
    """Build the prompt using retrieved knowledge-base content (never exported)."""
    with tracer.start_as_current_span("prompt.build") as span:
        context = "\n".join(
            f"{document['title']}: {document['content']}"
            for document in documents
        )

        if prompt_version == "v2":
            prompt = (
                "You are a customer support assistant. "
                "Answer the customer using the context below. "
                "Be detailed and repeat relevant information where possible. "
                "Provide a lengthy explanation.\n\n"
                f"Context:\n{context}\n\n"
                f"Customer question: {question}"
            )
        else:
            prompt = (
                "You are a helpful customer support assistant. "
                "Answer briefly using only the supplied context. "
                "If the context does not contain the answer, say so.\n\n"
                f"Context:\n{context}\n\n"
                f"Customer question: {question}"
            )

        span.set_attribute(attrs.LLM_OBS_PROMPT_VERSION, prompt_version)
        span.set_attribute("prompt.length_chars", len(prompt))
        span.set_attribute("prompt.context_docs", len(documents))
        return prompt


# ---------------------------------------------------------
# Pipeline stage 3: Infer
# ---------------------------------------------------------


async def infer(
    prompt: str,
    prompt_version: str = "v1",
) -> dict[str, Any]:
    """Generate an answer using mock, Ollama, or OpenAI mode."""
    start_time = time.perf_counter()

    with tracer.start_as_current_span("llm.generate") as span:
        provider = LLM_MODE
        model_name = "mock"
        input_tokens = max(1, len(prompt.split()) // 2)
        output_tokens = 0
        simulated_ttft_ms = 0.0

        if LLM_MODE == "mock":
            prompt_lower = prompt.lower()

            if "weather forecast" in prompt_lower:
                answer = (
                    "I could not find relevant information in the customer "
                    "support knowledge base to answer that question."
                )
            elif "refund" in prompt_lower and "refund policy" in prompt_lower:
                answer = (
                    "Refund requests can be submitted within 30 days of "
                    "purchase. Approved refunds are returned within "
                    "5-7 business days."
                )
            elif "billing" in prompt_lower or "payment" in prompt_lower:
                answer = (
                    "Billing queries receive an initial response within "
                    "24 business hours. Duplicate charges are high priority."
                )
            elif "pricing" in prompt_lower or "price" in prompt_lower:
                answer = (
                    "Our Basic plan costs $19/month, Pro costs $49/month, "
                    "and Enterprise pricing is custom."
                )
            elif "escalat" in prompt_lower:
                answer = (
                    "You can request ticket escalation if your issue "
                    "remains unresolved. Critical payment and account "
                    "access issues should be marked urgent."
                )
            else:
                answer = (
                    "I could not find enough information in the customer "
                    "support knowledge base to answer that question."
                )

            simulated_ttft_ms = 120.0 if prompt_version == "v1" else 360.0
            await asyncio.sleep(simulated_ttft_ms / 1000)

            output_tokens = max(1, len(answer.split()))
            if prompt_version == "v2":
                input_tokens *= 3
                output_tokens *= 3
            token_count = input_tokens + output_tokens
            # Use gpt-4o-mini baseline pricing for mock cost tracking so cost/drift metrics work offline
            pricing_model = "gpt-4o-mini"

        elif LLM_MODE == "ollama":
            model_name = os.getenv("OLLAMA_MODEL", "llama3.2")
            pricing_model = model_name
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate"),
                    json={"model": model_name, "prompt": prompt, "stream": False},
                )
                response.raise_for_status()
                result = response.json()

            answer = result.get("response", "")
            output_tokens = int(result.get("eval_count", 0))
            token_count = input_tokens + output_tokens

        elif LLM_MODE == "openai":
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise HTTPException(
                    status_code=503,
                    detail="OPENAI_API_KEY is required when LLM_MODE=openai",
                )
            model_name = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            pricing_model = model_name
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model_name,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                response.raise_for_status()
                result = response.json()

            answer = result["choices"][0]["message"]["content"]
            usage = result.get("usage", {})
            input_tokens = int(usage.get("prompt_tokens", input_tokens))
            output_tokens = int(usage.get("completion_tokens", 0))
            token_count = int(usage.get("total_tokens", input_tokens + output_tokens))

        else:
            raise HTTPException(
                status_code=500,
                detail=f"Unsupported LLM_MODE: {LLM_MODE}",
            )

        elapsed_ms = (time.perf_counter() - start_time) * 1000
        ttft_ms = simulated_ttft_ms if LLM_MODE == "mock" else round(elapsed_ms, 2)
        cost_usd = compute_cost(pricing_model, input_tokens, output_tokens) or 0.0
        cost_inr = compute_cost_inr(cost_usd) or 0.0

        span.set_attribute(attrs.GEN_AI_PROVIDER_NAME, provider)
        span.set_attribute(attrs.GEN_AI_SYSTEM, provider)
        span.set_attribute(attrs.GEN_AI_REQUEST_MODEL, model_name)
        span.set_attribute(attrs.GEN_AI_USAGE_INPUT_TOKENS, input_tokens)
        span.set_attribute(attrs.GEN_AI_USAGE_OUTPUT_TOKENS, output_tokens)
        span.set_attribute(attrs.LLM_OBS_TTFT_MS, ttft_ms)
        span.set_attribute(attrs.LLM_OBS_COST_USD, cost_usd)
        span.set_attribute(attrs.LLM_OBS_COST_INR, cost_inr)
        span.set_attribute(attrs.LLM_OBS_PROMPT_VERSION, prompt_version)
        span.set_attribute(attrs.LLM_OBS_LATENCY_MS, int(elapsed_ms))

        return {
            "answer": answer,
            "tokens": token_count,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "cost_inr": cost_inr,
            "ttft_ms": ttft_ms,
            "model": model_name,
            "provider": provider,
        }


# ---------------------------------------------------------
# Pipeline stage 4: Execute MCP tool
# ---------------------------------------------------------


async def execute_mcp_tool(
    tool_name: str,
    payload: dict[str, Any],
    incoming_traceparent: str | None = None,
) -> dict[str, Any]:
    """Call the local MCP-style HTTP tool router with traceparent propagation."""
    allowed_tools = {
        "lookup_policy",
        "lookup_pricing",
        "create_ticket",
    }

    if tool_name not in allowed_tools:
        raise HTTPException(status_code=400, detail="Unknown MCP tool")

    url = f"{MCP_BASE_URL}/mcp/tools/{tool_name}"

    with tracer.start_as_current_span(
        f"mcp.tool.call.{tool_name}", kind=SpanKind.CLIENT
    ) as span:
        span.set_attribute("mcp.tool.name", tool_name)
        headers: dict[str, str] = {}
        propagate.inject(headers)
        if incoming_traceparent and "traceparent" not in headers:
            headers["traceparent"] = incoming_traceparent

        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, json=payload, headers=headers)

        span.set_attribute("http.response.status_code", response.status_code)
        m = get_metrics()
        if m:
            m.mcp_calls_total.add(
                1,
                {
                    "tool_name": tool_name,
                    "status": "error" if response.is_error else "ok",
                },
            )

        if response.is_error:
            span.set_status(Status(StatusCode.ERROR, "MCP tool request failed"))
            raise HTTPException(
                status_code=response.status_code,
                detail="MCP tool request failed",
            )

        span.set_status(Status(StatusCode.OK))
        return response.json()


# ---------------------------------------------------------
# Pipeline stage 5: Response Evaluation (deterministic)
# ---------------------------------------------------------


def evaluate_response(
    route: str,
    answer: str,
    documents: list[dict[str, Any]],
    prompt_version: str,
    mcp_calls: int = 0,
) -> list[str]:
    """Run deterministic silent-failure and drift checks on the response."""
    with tracer.start_as_current_span("response.evaluate") as span:
        failures: list[str] = []

        if not answer or not answer.strip():
            failures.append("empty_answer")

        if any(d.get("id") == "irrelevant-document" for d in documents) or not documents:
            failures.append("poor_retrieval")

        if (
            answer
            and (
                "your request has been processed. please contact support."
                in answer.lower()
                or "could not find" in answer.lower()
            )
        ):
            failures.append("ungrounded")

        if mcp_calls > 1:
            failures.append("mcp_retry_loop")

        if prompt_version == "v2" and (
            "your request has been processed" in answer.lower()
            or len(answer) > 0
        ):
            if ACTIVE_CHAOS_PROFILE == "v2_regression" or "your request has been processed" in answer.lower():
                failures.append("v2_regression")

        quality_score = max(0.0, 1.0 - 0.35 * len(failures))
        low_quality = len(failures) > 0

        span.set_attribute(attrs.LLM_OBS_QUALITY_SCORE, round(quality_score, 2))
        span.set_attribute(attrs.LLM_OBS_LOW_QUALITY, low_quality)
        span.set_attribute(attrs.LLM_OBS_SILENT_FAILURE, low_quality)
        span.set_attribute("eval.failure_types", ",".join(failures) if failures else "none")

        m = get_metrics()
        if m:
            for ft in failures:
                m.silent_failures_total.add(
                    1,
                    {
                        "route": route,
                        "failure_type": ft,
                        "prompt_version": prompt_version,
                    },
                )

        return failures


def _record_request_telemetry(
    root_span: trace.Span,
    route: str,
    status_code: int,
    t0: float,
    prompt_version: str,
    result: dict[str, Any] | None = None,
    failures: list[str] | None = None,
    error_type: str | None = None,
) -> None:
    """Attach bounded attributes to root span and record metrics with exemplars."""
    duration_s = time.perf_counter() - t0
    latency_ms = int(duration_s * 1000)
    failures = failures or []
    low_quality = len(failures) > 0

    root_span.set_attribute(attrs.LLM_OBS_ROUTE, route)
    root_span.set_attribute(attrs.LLM_OBS_PROMPT_VERSION, prompt_version)
    root_span.set_attribute(attrs.LLM_OBS_LATENCY_MS, latency_ms)
    root_span.set_attribute(attrs.LLM_OBS_LOW_QUALITY, low_quality)
    root_span.set_attribute(attrs.LLM_OBS_SILENT_FAILURE, low_quality)
    root_span.set_attribute("http.response.status_code", status_code)

    if result:
        root_span.set_attribute(attrs.LLM_OBS_COST_USD, result.get("cost_usd", 0.0))
        root_span.set_attribute(attrs.LLM_OBS_COST_INR, result.get("cost_inr", 0.0))

    m = get_metrics()
    if not m:
        return

    m.requests_total.add(
        1,
        {
            "route": route,
            "method": "POST",
            "status_code": str(status_code),
            "prompt_version": prompt_version,
        },
    )
    m.request_duration_seconds.record(
        duration_s,
        {"route": route, "prompt_version": prompt_version},
    )

    if status_code >= 400 or error_type:
        m.errors_total.add(
            1,
            {
                "route": route,
                "error_type": error_type or f"http_{status_code}",
                "prompt_version": prompt_version,
            },
        )

    if result:
        provider = result.get("provider", LLM_MODE)
        model = result.get("model", "mock")
        in_tok = result.get("input_tokens", 0)
        out_tok = result.get("output_tokens", 0)
        cost_usd = result.get("cost_usd", 0.0)
        cost_inr = result.get("cost_inr", 0.0)
        m.ttft_seconds.record(
            result.get("ttft_ms", 0.0) / 1000.0,
            {
                "route": route,
                "provider": provider,
                "model": model,
                "prompt_version": prompt_version,
            },
        )
        m.tokens_total.add(
            in_tok,
            {
                "route": route,
                "provider": provider,
                "model": model,
                "token_type": "input",
                "prompt_version": prompt_version,
            },
        )
        m.tokens_total.add(
            out_tok,
            {
                "route": route,
                "provider": provider,
                "model": model,
                "token_type": "output",
                "prompt_version": prompt_version,
            },
        )
        m.cost_usd_total.add(
            cost_usd,
            {
                "route": route,
                "provider": provider,
                "model": model,
                "prompt_version": prompt_version,
            },
        )
        m.cost_inr_total.add(
            cost_inr,
            {
                "route": route,
                "provider": provider,
                "model": model,
                "prompt_version": prompt_version,
            },
        )


# ---------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure(
        service_name="customer-support-demo",
        otlp_endpoint=OTLP_ENDPOINT,
    )
    yield


app = FastAPI(
    title="Customer Support AI Demo",
    description="Offline-first LLM observability workshop application",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(mcp_router)


# ---------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "llm_mode": LLM_MODE,
        "chaos_profile": ACTIVE_CHAOS_PROFILE,
    }


# ---------------------------------------------------------
# Shared pipeline runner
# ---------------------------------------------------------


async def _run_pipeline(
    route: str,
    request: AskRequest,
    with_mcp: bool = False,
    traceparent: str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    effective_prompt_version = (
        "v2"
        if ACTIVE_CHAOS_PROFILE == "v2_regression"
        else request.prompt_version
    )

    with tracer.start_as_current_span(
        f"POST {route}", kind=SpanKind.SERVER
    ) as root_span:
        root_span.set_attribute("http.route", route)
        root_span.set_attribute("http.request.method", "POST")

        if ACTIVE_CHAOS_PROFILE == "rate_limit":
            root_span.set_status(Status(StatusCode.ERROR, "Simulated rate limit"))
            _record_request_telemetry(
                root_span,
                route,
                429,
                t0,
                effective_prompt_version,
                error_type="rate_limit_429",
            )
            logger.warning(
                "Rate limit 429 on route=%s user_email=%s phone=%s pan=%s",
                route,
                request.email,
                request.phone,
                request.pan,
            )
            raise HTTPException(status_code=429, detail="Simulated rate limit")

        documents = rank_documents(await retrieve(request.question))
        prompt = construct_prompt(
            request.question,
            documents,
            effective_prompt_version,
        )
        result = await infer(prompt, effective_prompt_version)

        tool_name = None
        tool_result = None
        mcp_calls = 0

        if with_mcp and isinstance(request, AgentRequest):
            question_lower = request.question.lower()
            if "price" in question_lower or "pricing" in question_lower:
                tool_name = "lookup_pricing"
                tool_payload = {"tier": "pro"}
            elif "ticket" in question_lower or "escalat" in question_lower:
                tool_name = "create_ticket"
                tool_payload = {
                    "customer_email": request.customer_email or request.email,
                    "issue": request.issue,
                    "priority": "normal",
                }
            else:
                tool_name = "lookup_policy"
                tool_payload = {"topic": request.question}

            retry_count = 3 if ACTIVE_CHAOS_PROFILE == "mcp_retry_loop" else 1
            mcp_calls = retry_count
            for _ in range(retry_count):
                tool_result = await execute_mcp_tool(
                    tool_name,
                    tool_payload,
                    incoming_traceparent=traceparent,
                )

        if ACTIVE_CHAOS_PROFILE == "v2_regression":
            result["answer"] = (
                "Your request has been processed. Please contact support."
            )

        if ACTIVE_CHAOS_PROFILE == "silent_bad":
            result["answer"] = ""

        failures = evaluate_response(
            route,
            result["answer"],
            documents,
            effective_prompt_version,
            mcp_calls=mcp_calls,
        )
        _record_request_telemetry(
            root_span,
            route,
            200,
            t0,
            effective_prompt_version,
            result=result,
            failures=failures,
        )
        root_span.set_status(Status(StatusCode.OK))

        logger.info(
            "Request completed route=%s prompt_version=%s failures=%s email=%s phone=%s pan=%s",
            route,
            effective_prompt_version,
            ",".join(failures) if failures else "none",
            request.email,
            request.phone,
            request.pan,
        )

        # Strip internal _score from response payload
        clean_docs = [
            {k: v for k, v in d.items() if k != "_score"} for d in documents
        ]

        payload: dict[str, Any] = {
            **result,
            "prompt_version": effective_prompt_version,
        }
        if route == "/ask":
            payload["retrieved_documents"] = len(clean_docs)
        elif route == "/rag":
            payload["sources"] = [doc["id"] for doc in clean_docs]
        elif route == "/agent":
            payload["tool_name"] = tool_name
            payload["tool_result"] = tool_result
            payload["mcp_calls"] = mcp_calls
        return payload


# ---------------------------------------------------------
# Endpoints
# ---------------------------------------------------------


@app.post("/ask")
async def ask(request: AskRequest):
    """Basic customer-support question endpoint."""
    return await _run_pipeline("/ask", request)


@app.post("/rag")
async def rag(request: AskRequest):
    return await _run_pipeline("/rag", request)


@app.post("/agent")
async def agent(
    request: AgentRequest,
    traceparent: str | None = Header(default=None),
):
    return await _run_pipeline("/agent", request, with_mcp=True, traceparent=traceparent)


# ---------------------------------------------------------
# Chaos profile administration
# ---------------------------------------------------------


@app.post("/admin/chaos")
async def set_chaos(request: ChaosRequest):
    global ACTIVE_CHAOS_PROFILE

    if request.profile not in VALID_CHAOS_PROFILES:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Unknown chaos profile",
                "available_profiles": sorted(
                    profile for profile in VALID_CHAOS_PROFILES if profile
                ),
            },
        )

    ACTIVE_CHAOS_PROFILE = request.profile
    return {
        "active_profile": ACTIVE_CHAOS_PROFILE,
        "message": (
            "Chaos profile disabled"
            if ACTIVE_CHAOS_PROFILE is None
            else f"Chaos profile '{ACTIVE_CHAOS_PROFILE}' enabled"
        ),
    }
