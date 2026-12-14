import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.redis import get_redis
from app.models.clinic import Doctor

logger = logging.getLogger(__name__)
CACHE_KEY = "cache:doctors:all"
CACHE_TTL_SECONDS = 300


async def list_doctors(
    db: AsyncSession,
    *,
    specialty: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    items: list[dict] | None = None
    try:
        redis = get_redis()
        cached = await redis.get(CACHE_KEY)
        if cached:
            items = json.loads(cached)
    except Exception as exc:
        logger.debug("Redis cache miss/unavailable for doctors: %s", type(exc).__name__)

    if items is None:
        res = await db.execute(select(Doctor).options(selectinload(Doctor.user)))
        doctors = res.scalars().all()
        items = [
            {
                "id": str(d.id),
                "full_name": d.user.full_name,
                "specialty": d.specialty,
                "slot_minutes": d.slot_minutes,
                "bio": d.bio,
            }
            for d in doctors
        ]
        try:
            redis = get_redis()
            await redis.set(CACHE_KEY, json.dumps(items), ex=CACHE_TTL_SECONDS)
        except Exception:
            pass

    if specialty:
        q = specialty.strip().lower()
        items = [d for d in items if q in d["specialty"].lower()]

    return items[offset : offset + limit]


async def get_doctor_by_id(db: AsyncSession, doctor_id: uuid.UUID) -> Doctor | None:
    res = await db.execute(
        select(Doctor).options(selectinload(Doctor.user)).where(Doctor.id == doctor_id)
    )
    return res.scalar_one_or_none()
