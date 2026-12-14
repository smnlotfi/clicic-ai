import asyncio
import json
from typing import Any

from app.agent.context import AgentContext
from app.agent.llm.base import LLMClient
from app.agent.tools import READ_ONLY_TOOLS, TOOL_SCHEMAS, execute_tool
from app.agent.tracing import Tracer

MAX_ITERATIONS = 6
MAX_TOOL_RESULT_CHARS = 4000


async def run_agent_loop(
    *,
    ctx: AgentContext,
    messages: list[dict[str, Any]],
    llm_client: LLMClient,
    tracer: Tracer,
    on_progress=None,
) -> str:
    seen_tool_calls: dict[str, str] = {}

    for _ in range(MAX_ITERATIONS):
        async with tracer.step("llm_call", "agent_completion") as st:
            resp = await llm_client.complete(
                messages=messages,
                role="agent",
                tools=TOOL_SCHEMAS,
                temperature=0.2,
                max_tokens=700,
            )
            st.prompt_tokens = resp.prompt_tokens
            st.completion_tokens = resp.completion_tokens
            st.cost_usd = resp.cost_usd
            st.output_json = {"model": resp.model_used, "fallback_used": resp.fallback_used}

        if not resp.tool_calls:
            return resp.content or ""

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

        # Execute read-only tools in parallel when safe (P4)
        all_readonly = all(tc.name in READ_ONLY_TOOLS for tc in resp.tool_calls)

        async def _run_one(tc) -> tuple[str, str]:
            dedup_key = f"{ctx.run_id}:{tc.id}"
            if dedup_key in seen_tool_calls:
                return tc.id, seen_tool_calls[dedup_key]
            if on_progress:
                await on_progress(f"tool:{tc.name}")
            async with tracer.step("tool_call", tc.name, {"arguments": tc.arguments[:300]}) as tst:
                result = await execute_tool(tc.name, tc.arguments, ctx)
                raw_out = json.dumps(result, ensure_ascii=False)[:MAX_TOOL_RESULT_CHARS]
                tst.output_json = {"ok": result.get("ok", False)}
                seen_tool_calls[dedup_key] = raw_out
                return tc.id, raw_out

        if all_readonly and len(resp.tool_calls) > 1:
            results = await asyncio.gather(*(_run_one(tc) for tc in resp.tool_calls))
        else:
            results = [await _run_one(tc) for tc in resp.tool_calls]

        for tc_id, content in results:
            messages.append({"role": "tool", "tool_call_id": tc_id, "content": content})

    return "I reached the maximum number of steps for this request. Please clarify or try again."
