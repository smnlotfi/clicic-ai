import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_ctx
from app.core.ratelimit import get_client_ip
from app.models.clinic import AuditLog


async def record_audit(
    db: AsyncSession,
    *,
    actor_user_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    request: Request | None = None,
) -> None:
    entry = AuditLog(
        id=uuid.uuid4(),
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip=get_client_ip(request) if request else None,
        request_id=request_id_ctx.get(),
    )
    db.add(entry)
