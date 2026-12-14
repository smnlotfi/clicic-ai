import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from functools import lru_cache
from typing import Any, Literal

for _k in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
    if os.environ.get(_k, "").startswith("socks://"):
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


def _is_fallback_model(primary_model: str, model_used: str) -> bool:
    if not model_used:
        return False
    if model_used == primary_model:
        return False
    primary_base = primary_model.split("/")[-1]
    used_base = model_used.split("/")[-1]
    if used_base == primary_base or used_base.startswith(f"{primary_base}-"):
        return False
    return True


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
        on_delta: Callable[[str], Awaitable[None]] | None = None,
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

        if on_delta is not None and response_format is None:
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}
            content_parts: list[str] = []
            tc_acc: dict[int, dict[str, str]] = {}
            p_tokens = 0
            c_tokens = 0
            model_used = self._primary_models[role]
            last_chunk = None

            async with self._semaphore:
                stream_resp = await self.router.acompletion(**kwargs)
                if hasattr(stream_resp, "__aiter__"):
                    async for chunk in stream_resp:
                        last_chunk = chunk
                        c_model = getattr(chunk, "model", None)
                        if c_model:
                            model_used = str(c_model)
                        usage = getattr(chunk, "usage", None)
                        if usage is not None:
                            p_tokens = int(getattr(usage, "prompt_tokens", 0) or p_tokens)
                            c_tokens = int(getattr(usage, "completion_tokens", 0) or c_tokens)

                        choices = getattr(chunk, "choices", None) or []
                        if not choices:
                            continue
                        delta = getattr(choices[0], "delta", None)
                        if delta is None:
                            continue

                        raw_tcs = getattr(delta, "tool_calls", None) or []
                        for tc in raw_tcs:
                            idx = int(getattr(tc, "index", 0) or 0)
                            entry = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if getattr(tc, "id", None):
                                entry["id"] = str(tc.id)
                            fn = getattr(tc, "function", None)
                            if fn is not None:
                                if getattr(fn, "name", None):
                                    entry["name"] += str(fn.name)
                                if getattr(fn, "arguments", None):
                                    entry["arguments"] += str(fn.arguments)

                        piece = getattr(delta, "content", None)
                        if piece and not tc_acc:
                            content_parts.append(piece)
                            await on_delta(piece)

                    elapsed = time.perf_counter() - start
                    fallback_used = _is_fallback_model(self._primary_models[role], model_used)
                    cost = compute_cost_usd(model_used, p_tokens, c_tokens, litellm_response=last_chunk)

                    LLM_CALL_LATENCY.labels(role=role, model=model_used).observe(elapsed)
                    LLM_TOKENS_TOTAL.labels(role=role, kind="prompt").inc(p_tokens)
                    LLM_TOKENS_TOTAL.labels(role=role, kind="completion").inc(c_tokens)
                    LLM_COST_USD_TOTAL.labels(role=role).inc(cost)
                    if fallback_used:
                        LLM_FALLBACK_USAGE_TOTAL.labels(role=role, model=model_used).inc()

                    tool_calls = [
                        ToolCallRequest(
                            id=tc_acc[idx]["id"] or f"call_{idx}",
                            name=tc_acc[idx]["name"],
                            arguments=tc_acc[idx]["arguments"] or "{}",
                        )
                        for idx in sorted(tc_acc)
                    ]
                    return LLMResponse(
                        content="".join(content_parts) if content_parts else None,
                        tool_calls=tool_calls,
                        prompt_tokens=p_tokens,
                        completion_tokens=c_tokens,
                        cost_usd=cost,
                        model_used=model_used,
                        fallback_used=fallback_used,
                    )
                else:
                    resp = stream_resp
        else:
            async with self._semaphore:
                resp = await self.router.acompletion(**kwargs)

        elapsed = time.perf_counter() - start

        choice = resp.choices[0]
        msg = choice.message
        usage = getattr(resp, "usage", None)
        p_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        model_used = str(getattr(resp, "model", "") or self._primary_models[role])
        fallback_used = _is_fallback_model(self._primary_models[role], model_used)

        cost = compute_cost_usd(model_used, p_tokens, c_tokens, litellm_response=resp)

        LLM_CALL_LATENCY.labels(role=role, model=model_used).observe(elapsed)
        LLM_TOKENS_TOTAL.labels(role=role, kind="prompt").inc(p_tokens)
        LLM_TOKENS_TOTAL.labels(role=role, kind="completion").inc(c_tokens)
        LLM_COST_USD_TOTAL.labels(role=role).inc(cost)
        if fallback_used:
            LLM_FALLBACK_USAGE_TOTAL.labels(role=role, model=model_used).inc()

        tool_calls_out: list[ToolCallRequest] = []
        raw_tcs = getattr(msg, "tool_calls", None) or []
        for tc in raw_tcs:
            tool_calls_out.append(
                ToolCallRequest(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=tc.function.arguments or "{}",
                )
            )

        content = getattr(msg, "content", None)
        if on_delta is not None and content and not tool_calls_out:
            await on_delta(content)

        return LLMResponse(
            content=content,
            tool_calls=tool_calls_out,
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
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        async def _push(piece: str) -> None:
            await queue.put(piece)

        async def _run() -> None:
            try:
                await self.complete(
                    messages=messages,
                    role=role,
                    tools=tools,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    on_delta=_push,
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(_run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()


async def check_moderation_non_blocking(text: str) -> bool:
    """Optional OpenAI moderation check (S6). Failure never breaks the flow."""
    settings = get_settings()
    if not settings.LLM_API_KEY or settings.LLM_API_KEY == "sk-replace-me" or settings.LLM_BASE_URL:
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
