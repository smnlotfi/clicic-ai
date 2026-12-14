import json
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.service import AgentService
from app.channels.base import OutboundMessage
from app.channels.registry import get_channel_adapter
from app.core.db import get_db, set_rls_context
from app.core.ratelimit import check_rate_limit

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/{channel}")
async def receive_webhook(
    channel: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    adapter = get_channel_adapter(channel)
    if adapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown channel")

    raw_bytes = await request.body()
    headers = {k: v for k, v in request.headers.items()}
    if not adapter.verify_request(raw_bytes, headers):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature")

    await check_rate_limit(f"webhook_{channel}", "channel_global", 120, 60)

    payload = json.loads(raw_bytes.decode("utf-8"))
    inbound = adapter.parse_inbound(payload, headers)
    if not inbound.external_user_id or not inbound.text:
        return {"ok": True, "ignored": True}

    await check_rate_limit(f"webhook_user_{channel}", inbound.external_user_id, 20, 60)

    principal = await adapter.resolve_user(inbound, db)
    if principal is None or principal.patient_id is None:
        await adapter.send(
            inbound.external_user_id,
            OutboundMessage(text="Please link your account in the Smart Clinic web app first."),
        )
        return {"ok": True, "linked": False}

    await set_rls_context(db, user_id=principal.user_id, role=principal.role)
    res = await AgentService().handle_message(
        db=db,
        user_id=principal.user_id,
        patient_id=principal.patient_id,
        text=inbound.text,
        channel=channel,
    )
    await adapter.send(inbound.external_user_id, OutboundMessage(text=res["reply"]))
    return {"ok": True, "linked": True, "status": res["status"]}
