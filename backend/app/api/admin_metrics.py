from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.registry import _ADAPTERS
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import Principal, require_admin
from app.core.security import verify_csrf
from app.models.clinic import AgentRun, AgentStep, ChannelIdentity, ClinicInfo

router = APIRouter(prefix="/admin", tags=["admin"])


class ClinicInfoUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: dict[str, str] = Field(default_factory=dict)


@router.get("/metrics")
async def get_agent_metrics(
    _: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    settings = get_settings()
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

    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    today_cost = (
        await db.execute(
            select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
                AgentRun.created_at >= day_start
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
        "today_cost_usd": float(today_cost or 0),
        "daily_cost_cap_usd_global": settings.DAILY_COST_CAP_USD_GLOBAL,
        "daily_cost_cap_usd_per_user": settings.DAILY_COST_CAP_USD_PER_USER,
    }


@router.get("/channels")
async def get_channels_status(
    _: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    counts_res = await db.execute(
        select(ChannelIdentity.channel, func.count(ChannelIdentity.id)).group_by(
            ChannelIdentity.channel
        )
    )
    counts = {row[0]: int(row[1]) for row in counts_res.all()}

    planned = {
        "web": {"label": "Web Chat", "webhook_path": "/chat/messages/stream"},
        "telegram": {"label": "Telegram Bot", "webhook_path": "/webhooks/telegram"},
        "whatsapp": {"label": "WhatsApp Business", "webhook_path": "/webhooks/whatsapp"},
        "instagram": {"label": "Instagram Direct", "webhook_path": "/webhooks/instagram"},
    }

    channels = []
    for key, meta in planned.items():
        active = key in _ADAPTERS
        channels.append(
            {
                "channel": key,
                "label": meta["label"],
                "active": active,
                "status": "active" if active else "adapter_ready_pending",
                "linked_identities": counts.get(key, 0),
                "webhook_path": meta["webhook_path"],
            }
        )
    return {"channels": channels}


@router.get("/config")
async def get_admin_config(
    _: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    settings = get_settings()
    info_res = await db.execute(select(ClinicInfo))
    clinic_info = {row.key: row.value for row in info_res.scalars().all()}

    return {
        "runtime": {
            "app_name": settings.APP_NAME,
            "environment": settings.ENVIRONMENT,
            "clinic_timezone": settings.CLINIC_TIMEZONE,
            "emergency_number": settings.EMERGENCY_NUMBER,
            "cancellation_min_hours": settings.CANCELLATION_MIN_HOURS,
            "max_booking_days_ahead": settings.MAX_BOOKING_DAYS_AHEAD,
            "message_retention_days": settings.MESSAGE_RETENTION_DAYS,
            "reminder_interval_seconds": settings.REMINDER_INTERVAL_SECONDS,
            "llm_model_agent": settings.LLM_MODEL_AGENT,
            "llm_model_guard": settings.LLM_MODEL_GUARD,
            "llm_model_summary": settings.LLM_MODEL_SUMMARY,
            "llm_model_agent_fallback": settings.LLM_MODEL_AGENT_FALLBACK,
            "llm_timeout_seconds": settings.LLM_TIMEOUT_SECONDS,
            "llm_base_url_configured": bool(settings.LLM_BASE_URL),
            "daily_cost_cap_usd_per_user": settings.DAILY_COST_CAP_USD_PER_USER,
            "daily_cost_cap_usd_global": settings.DAILY_COST_CAP_USD_GLOBAL,
        },
        "clinic_info": clinic_info,
    }


@router.put("/clinic-info", dependencies=[Depends(verify_csrf)])
async def update_clinic_info(
    body: ClinicInfoUpdate,
    request: Request,
    principal: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    allowed_keys = {"hours", "location", "cancellation_policy", "phone"}
    for key, val in body.items.items():
        if key not in allowed_keys:
            continue
        cleaned = val.strip()
        res = await db.execute(select(ClinicInfo).where(ClinicInfo.key == key))
        row = res.scalar_one_or_none()
        if row is None:
            db.add(ClinicInfo(key=key, value=cleaned))
        else:
            row.value = cleaned

    await record_audit(
        db,
        actor_user_id=principal.user_id,
        action="clinic_info_updated",
        resource_type="clinic_info",
        request=request,
    )
    await db.commit()

    info_res = await db.execute(select(ClinicInfo))
    return {"clinic_info": {row.key: row.value for row in info_res.scalars().all()}}
