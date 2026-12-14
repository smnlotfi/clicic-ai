from collections.abc import AsyncIterator, Callable
from typing import Any, Literal

from app.agent.llm.base import LLMResponse


class FakeLLMClient:
    """Scriptable fake LLMClient for deterministic tests."""

    def __init__(
        self,
        handler: Callable[[list[dict[str, Any]], str, list[dict[str, Any]] | None], LLMResponse] | None = None,
        *,
        simulate_primary_failure: bool = False,
        simulate_total_failure: bool = False,
    ) -> None:
        self.handler = handler
        self.simulate_primary_failure = simulate_primary_failure
        self.simulate_total_failure = simulate_total_failure
        self.calls: list[dict[str, Any]] = []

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
        self.calls.append({"role": role, "messages": messages, "tools": tools})

        if self.simulate_total_failure:
            raise RuntimeError("Simulated total LLM outage")

        if role == "guard":
            return LLMResponse(
                content='{"emergency": false, "reason": "routine"}',
                prompt_tokens=20,
                completion_tokens=10,
                cost_usd=0.00001,
                model_used="fake-guard",
                fallback_used=self.simulate_primary_failure,
            )

        if role == "summary":
            return LLMResponse(
                content="Reason for visit: Routine checkup.\nReported symptoms: None specified.",
                prompt_tokens=40,
                completion_tokens=20,
                cost_usd=0.00002,
                model_used="fake-summary",
                fallback_used=self.simulate_primary_failure,
            )

        if self.handler is not None:
            resp = self.handler(messages, role, tools)
            if self.simulate_primary_failure:
                resp.fallback_used = True
                resp.model_used = "fake-fallback-model"
            return resp

        return LLMResponse(
            content="Hello! How can I help you with your clinic appointment today?",
            prompt_tokens=30,
            completion_tokens=15,
            cost_usd=0.00002,
            model_used="fake-fallback-model" if self.simulate_primary_failure else "fake-agent",
            fallback_used=self.simulate_primary_failure,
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
        resp = await self.complete(messages=messages, role=role, tools=tools)
        if resp.content:
            yield resp.content
