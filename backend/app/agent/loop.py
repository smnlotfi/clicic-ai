import inspect
import json
from typing import Any

from app.agent.context import AgentContext
from app.agent.llm.base import LLMClient
from app.agent.tools import TOOL_SCHEMAS, execute_tool
from app.agent.tracing import Tracer

MAX_ITERATIONS = 6
MAX_TOOL_RESULT_CHARS = 4000


def _safe_trace_input(raw_args: str) -> dict[str, Any]:
    """Trace rows are not encrypted, so free-text medical fields must not be stored."""
    try:
        args = json.loads(raw_args or "{}")
        return {"arguments": {k: ("[redacted]" if k == "reason" else v) for k, v in args.items()}}
    except (json.JSONDecodeError, AttributeError):
        return {"arguments": "[unparseable]"}


async def run_agent_loop(
    *,
    ctx: AgentContext,
    messages: list[dict[str, Any]],
    llm_client: LLMClient,
    tracer: Tracer,
    on_progress=None,
    on_delta=None,
) -> str:
    seen_tool_calls: dict[str, str] = {}
    supports_delta = "on_delta" in inspect.signature(llm_client.complete).parameters

    for _ in range(MAX_ITERATIONS):
        streamed_any = False

        async def _handle_delta(piece: str) -> None:
            nonlocal streamed_any
            if on_delta and piece:
                streamed_any = True
                await on_delta(piece)

        async with tracer.step("llm_call", "agent_completion") as st:
            kwargs: dict[str, Any] = {
                "messages": messages,
                "role": "agent",
                "tools": TOOL_SCHEMAS,
                "temperature": 0.2,
                "max_tokens": 700,
            }
            if supports_delta and on_delta is not None:
                kwargs["on_delta"] = _handle_delta

            resp = await llm_client.complete(**kwargs)
            st.prompt_tokens = resp.prompt_tokens
            st.completion_tokens = resp.completion_tokens
            st.cost_usd = resp.cost_usd
            st.output_json = {"model": resp.model_used, "fallback_used": resp.fallback_used}

        if not resp.tool_calls:
            text = resp.content or ""
            if on_delta is not None and not streamed_any and text:
                await on_delta(text)
            return text

        messages.append(
            {
                "role": "assistant",
                "content": resp.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": tc.arguments},
                    }
                    for tc in resp.tool_calls
                ],
            }
        )

        # Tools share one AsyncSession, which does not allow concurrent use: run in order
        async def _run_one(tc) -> tuple[str, str]:
            dedup_key = f"{ctx.run_id}:{tc.id}"
            if dedup_key in seen_tool_calls:
                return tc.id, seen_tool_calls[dedup_key]
            if on_progress:
                await on_progress(f"tool:{tc.name}")
            async with tracer.step("tool_call", tc.name, _safe_trace_input(tc.arguments)) as tst:
                result = await execute_tool(tc.name, tc.arguments, ctx)
                raw_out = json.dumps(result, ensure_ascii=False)[:MAX_TOOL_RESULT_CHARS]
                tst.output_json = {"ok": result.get("ok", False)}
                seen_tool_calls[dedup_key] = raw_out
                return tc.id, raw_out

        results = [await _run_one(tc) for tc in resp.tool_calls]

        for tc_id, content in results:
            messages.append({"role": "tool", "tool_call_id": tc_id, "content": content})

    return "I reached the maximum number of steps for this request. Please clarify or try again."
