import asyncio
import logging
import time
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any, Literal

import os
for _k in ('ALL_PROXY', 'all_proxy', 'HTTP_PROXY', 'http_proxy', 'HTTPS_PROXY', 'https_proxy'):
    if os.environ.get(_k, '').startswith('socks://'):
        os.environ.pop(_k, None)
import litellm
from litellm import Router

from app.agent.llm.base import LLMResponse, ToolCallRequest
from app.agent.pricing import compute_cost_usd
from app.core.config import get_settings
from app.core.metrics import (
    LLM_CALL_LATENCY,
    LLM_COST_USD_TOTAL,
    LLM_FALLBACK_USAGE_TOTAL,
    LLM_TOKENS_TOTAL,
)

logger = logging.getLogger(__name__)


class LiteLLMClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        self._semaphore = asyncio.Semaphore(20)

        model_list = []
        fallbacks = []
        for role in ("agent", "guard", "summary"):
            primary_params = settings.get_llm_deployment(role, fallback=False)
            fallback_params = settings.get_llm_deployment(role, fallback=True)
            model_list.append({"model_name": role, "litellm_params": primary_params})
            model_list.append({"model_name": f"{role}_fallback", "litellm_params": fallback_params})
            fallbacks.append({role: [f"{role}_fallback"]})

        self._primary_models = {
            "agent": settings.LLM_MODEL_AGENT,
            "guard": settings.LLM_MODEL_GUARD,
            "summary": settings.LLM_MODEL_SUMMARY,
        }

        self.router = Router(
            model_list=model_list,
            fallbacks=fallbacks,
            num_retries=2,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            cooldown_time=60,
            allowed_fails=2,
        )

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        role: Literal["agent", "guard", "summary"],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 700,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": role,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_format:
            kwargs["response_format"] = response_format

        start = time.perf_counter()
        async with self._semaphore:
            resp = await self.router.acompletion(**kwargs)
        elapsed = time.perf_counter() - start

        choice = resp.choices[0]
        msg = choice.message
        usage = getattr(resp, "usage", None)
        p_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        model_used = str(getattr(resp, "model", "") or self._primary_models[role])
        primary_base = self._primary_models[role].split("/")[-1]
        used_base = model_used.split("/")[-1]
        fallback_used = used_base != primary_base and model_used != self._primary_models[role]

        cost = compute_cost_usd(model_used, p_tokens, c_tokens, litellm_response=resp)

        LLM_CALL_LATENCY.labels(role=role, model=model_used).observe(elapsed)
        LLM_TOKENS_TOTAL.labels(role=role, kind="prompt").inc(p_tokens)
        LLM_TOKENS_TOTAL.labels(role=role, kind="completion").inc(c_tokens)
        LLM_COST_USD_TOTAL.labels(role=role).inc(cost)
        if fallback_used:
            LLM_FALLBACK_USAGE_TOTAL.labels(role=role, model=model_used).inc()

        tool_calls: list[ToolCallRequest] = []
        raw_tcs = getattr(msg, "tool_calls", None) or []
        for tc in raw_tcs:
            tool_calls.append(
                ToolCallRequest(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments or "{}",
                )
            )

        return LLMResponse(
            content=getattr(msg, "content", None),
            tool_calls=tool_calls,
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
            cost_usd=cost,
            model_used=model_used,
            fallback_used=fallback_used,
        )

    async def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        role: Literal["agent", "guard", "summary"],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 700,
    ) -> AsyncIterator[str]:
        resp = await self.complete(
            messages=messages,
            role=role,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if resp.content:
            yield resp.content


async def check_moderation_non_blocking(text: str) -> bool:
    """Optional OpenAI moderation check (S6). Failure never breaks the flow."""
    settings = get_settings()
    if not settings.LLM_API_KEY or settings.LLM_API_KEY == "sk-replace-me":
        return False
    try:
        resp = await litellm.amoderation(input=text, api_key=settings.LLM_API_KEY)
        results = getattr(resp, "results", [])
        return bool(results and getattr(results[0], "flagged", False))
    except Exception:
        return False


@lru_cache
def get_llm_client() -> LiteLLMClient:
    return LiteLLMClient()
