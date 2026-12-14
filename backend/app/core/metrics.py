from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUEST_LATENCY = Histogram(
    "clinic_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path", "status"],
)
LLM_CALL_LATENCY = Histogram(
    "clinic_llm_call_duration_seconds",
    "LLM call latency in seconds",
    ["role", "model"],
)
LLM_TOKENS_TOTAL = Counter(
    "clinic_llm_tokens_total",
    "Total LLM tokens consumed",
    ["role", "kind"],
)
LLM_COST_USD_TOTAL = Counter(
    "clinic_llm_cost_usd_total",
    "Total LLM cost in USD",
    ["role"],
)
GUARDRAIL_TRIGGERS_TOTAL = Counter(
    "clinic_guardrail_triggers_total",
    "Emergency guardrail trigger count",
    ["layer"],
)
RATE_LIMIT_REJECTIONS_TOTAL = Counter(
    "clinic_rate_limit_rejections_total",
    "Rate limit 429 rejections",
    ["scope"],
)
BOOKING_CONFLICTS_TOTAL = Counter(
    "clinic_booking_conflicts_total",
    "Booking conflict count",
    ["reason"],
)
LLM_FALLBACK_USAGE_TOTAL = Counter(
    "clinic_llm_fallback_usage_total",
    "LLM fallback model usage count",
    ["role", "model"],
)

router = APIRouter(tags=["observability"])


@router.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
