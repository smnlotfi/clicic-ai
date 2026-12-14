from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Principal, require_doctor
from app.models.clinic import AgentRun, AgentStep

router = APIRouter(prefix="/doctor", tags=["metrics"])


@router.get("/metrics")
async def get_agent_metrics(
    _: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
) -> dict:
    agg = await db.execute(
        select(
            func.count(AgentRun.id),
            func.coalesce(func.avg(AgentRun.latency_ms), 0),
            func.coalesce(func.sum(AgentRun.prompt_tokens), 0),
            func.coalesce(func.sum(AgentRun.completion_tokens), 0),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
        )
    )
    total_runs, avg_latency, p_tok, c_tok, total_cost = agg.one()
    err_count = (
        await db.execute(select(func.count(AgentRun.id)).where(AgentRun.status == "error"))
    ).scalar_one()
    fallback_count = (
        await db.execute(
            select(func.count(AgentStep.id)).where(
                AgentStep.kind == "llm_call",
                AgentStep.output_json["fallback_used"].astext == "true",
            )
        )
    ).scalar_one()

    total_runs_i = int(total_runs or 0)
    return {
        "total_runs": total_runs_i,
        "avg_latency_ms": round(float(avg_latency or 0), 2),
        "error_rate": round((int(err_count or 0) / total_runs_i), 4) if total_runs_i else 0.0,
        "total_prompt_tokens": int(p_tok or 0),
        "total_completion_tokens": int(c_tok or 0),
        "total_cost_usd": float(total_cost or 0),
        "fallback_calls": int(fallback_count or 0),
    }
