import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.deps import Principal
from app.models.clinic import TimeBlock
from app.services.exceptions import ConflictError, DomainError, NotFoundError


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        tz = ZoneInfo(get_settings().CLINIC_TIMEZONE)
        return dt.replace(tzinfo=tz).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


async def create_time_block(
    db: AsyncSession,
    principal: Principal,
    *,
    start_time: datetime,
    end_time: datetime,
    reason: str | None = None,
) -> dict:
    if principal.doctor_id is None:
        raise NotFoundError("Doctor profile not found")

    s_utc = _normalize_utc(start_time)
    e_utc = _normalize_utc(end_time)
    if s_utc >= e_utc:
        raise DomainError("end_time must be after start_time")

    block_id = uuid.uuid4()
    block = TimeBlock(
        id=block_id,
        doctor_id=principal.doctor_id,
        during=func.tstzrange(s_utc, e_utc, "[)"),
        reason=reason,
    )
    db.add(block)
    try:
        await db.flush()
        await db.commit()
    except (IntegrityError, DBAPIError) as exc:
        await db.rollback()
        orig = getattr(exc, "orig", exc)
        pgcode = getattr(orig, "pgcode", None)
        msg = str(orig).lower()
        if pgcode == "P0003" or "overlaps an existing booked appointment" in msg:
            raise ConflictError("Time block overlaps an existing booked appointment") from exc
        if pgcode == "23P01" or "no_doctor_time_block_overlap" in msg:
            raise ConflictError("Time block overlaps an existing time block") from exc
        raise

    return {
        "id": block_id,
        "doctor_id": principal.doctor_id,
        "start_time": s_utc,
        "end_time": e_utc,
        "reason": reason,
    }


async def list_time_blocks(
    db: AsyncSession,
    principal: Principal,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    if principal.doctor_id is None:
        return []
    res = await db.execute(
        select(
            TimeBlock,
            func.lower(TimeBlock.during),
            func.upper(TimeBlock.during),
        )
        .where(TimeBlock.doctor_id == principal.doctor_id)
        .order_by(func.lower(TimeBlock.during).asc())
        .limit(limit)
        .offset(offset)
    )
    return [
        {
            "id": tb.id,
            "doctor_id": tb.doctor_id,
            "start_time": s,
            "end_time": e,
            "reason": tb.reason,
        }
        for tb, s, e in res.all()
    ]


async def delete_time_block(
    db: AsyncSession,
    principal: Principal,
    *,
    block_id: uuid.UUID,
) -> None:
    if principal.doctor_id is None:
        raise NotFoundError("Time block not found")
    res = await db.execute(
        select(TimeBlock).where(
            TimeBlock.id == block_id,
            TimeBlock.doctor_id == principal.doctor_id,
        )
    )
    tb = res.scalar_one_or_none()
    if tb is None:
        raise NotFoundError("Time block not found")
    await db.delete(tb)
    await db.commit()
