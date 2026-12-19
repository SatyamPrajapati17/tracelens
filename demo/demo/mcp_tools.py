"""Local MCP-style tools for the Customer Support demo.

These endpoints simulate a separate tool service. The agent calls
them over HTTP with W3C traceparent propagation.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Request
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import BaseModel, Field

router = APIRouter(prefix="/mcp/tools", tags=["MCP Tools"])
tracer = trace.get_tracer("customer-support-mcp")
logger = logging.getLogger("tracelens.mcp")


# -------------------------------------------------------------------
# Customer Support Knowledge Base
# -------------------------------------------------------------------

POLICIES = {
    "refund": {
        "title": "Refund Policy",
        "content": (
            "Customers can request a refund within 30 days of purchase. "
            "Refund requests must include the order ID. Approved refunds "
            "are returned to the original payment method within 5-7 business days."
        ),
    },
    "billing": {
        "title": "Billing Support SLA",
        "content": (
            "Billing queries receive an initial response within 24 business "
            "hours. Duplicate charges and failed payments are treated as "
            "high-priority billing incidents."
        ),
    },
    "escalation": {
        "title": "Ticket Escalation",
        "content": (
            "Customers can request escalation when an issue remains "
            "unresolved after the initial support response. Critical "
            "account access and payment issues should be marked urgent."
        ),
    },
}

PRICING = {
    "basic": {
        "name": "Basic",
        "monthly_price": 19,
        "currency": "USD",
        "features": ["1 user"],
    },
    "pro": {
        "name": "Pro",
        "monthly_price": 49,
        "currency": "USD",
        "features": ["5 users"],
    },
    "enterprise": {
        "name": "Enterprise",
        "monthly_price": None,
        "currency": "USD",
        "features": ["Custom pricing", "Dedicated support"],
    },
}


class PolicyRequest(BaseModel):
    topic: str = Field(min_length=1)


class PricingRequest(BaseModel):
    tier: str = Field(min_length=1)


class TicketRequest(BaseModel):
    customer_email: str
    issue: str = Field(min_length=1)
    priority: str = "normal"


def _mcp_span(raw_request: Request, tool_name: str):
    ctx = propagate.extract(dict(raw_request.headers))
    return tracer.start_as_current_span(
        f"mcp.tool.execute.{tool_name}",
        context=ctx,
        kind=SpanKind.SERVER,
    )


@router.post("/lookup_policy")
async def lookup_policy(request: PolicyRequest, raw_request: Request) -> dict[str, Any]:
    """Look up a Customer Support policy."""
    with _mcp_span(raw_request, "lookup_policy") as span:
        span.set_attribute("mcp.tool.name", "lookup_policy")
        topic = request.topic.lower().strip()

        for key, policy in POLICIES.items():
            if key in topic or topic in key:
                span.set_attribute("mcp.tool.found", True)
                span.set_status(Status(StatusCode.OK))
                logger.info("MCP tool lookup_policy succeeded found=true")
                return {"found": True, **policy}

        span.set_attribute("mcp.tool.found", False)
        span.set_status(Status(StatusCode.OK))
        logger.info("MCP tool lookup_policy completed found=false")
        return {
            "found": False,
            "message": "No matching policy was found.",
        }


@router.post("/lookup_pricing")
async def lookup_pricing(request: PricingRequest, raw_request: Request) -> dict[str, Any]:
    """Look up a subscription plan."""
    with _mcp_span(raw_request, "lookup_pricing") as span:
        span.set_attribute("mcp.tool.name", "lookup_pricing")
        tier = request.tier.lower().strip()
        pricing = PRICING.get(tier)

        if not pricing:
            span.set_attribute("mcp.tool.found", False)
            span.set_status(Status(StatusCode.OK))
            logger.info("MCP tool lookup_pricing completed found=false")
            return {
                "found": False,
                "message": "Pricing tier not found.",
                "available_tiers": list(PRICING.keys()),
            }

        span.set_attribute("mcp.tool.found", True)
        span.set_status(Status(StatusCode.OK))
        logger.info("MCP tool lookup_pricing succeeded found=true")
        return {"found": True, **pricing}


@router.post("/create_ticket")
async def create_ticket(request: TicketRequest, raw_request: Request) -> dict[str, Any]:
    """Create a simulated support ticket."""
    with _mcp_span(raw_request, "create_ticket") as span:
        span.set_attribute("mcp.tool.name", "create_ticket")
        span.set_attribute("mcp.ticket.priority", request.priority)
        span.set_status(Status(StatusCode.OK))
        # Log includes customer_email intentionally to prove RedactingLogRecordProcessor masks it.
        logger.info(
            "MCP tool create_ticket created ticket for customer=%s priority=%s",
            request.customer_email,
            request.priority,
        )
        return {
            "created": True,
            "ticket_id": f"TKT-{uuid.uuid4().hex[:8].upper()}",
            "customer_email": request.customer_email,
            "issue": request.issue,
            "priority": request.priority,
            "status": "open",
            "message": "Your support ticket has been created.",
        }
