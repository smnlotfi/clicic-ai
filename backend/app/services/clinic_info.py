import json
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.models.clinic import ClinicInfo

logger = logging.getLogger(__name__)
CACHE_KEY = "cache:clinic_info:all"
CACHE_TTL_SECONDS = 300


async def get_clinic_info(db: AsyncSession, topic: str = "all") -> dict[str, str]:
    data: dict[str, str] | None = None
    try:
        redis = get_redis()
        cached = await redis.get(CACHE_KEY)
        if cached:
            data = json.loads(cached)
    except Exception as exc:
        logger.debug("Redis cache miss/unavailable for clinic_info: %s", type(exc).__name__)

    if data is None:
        res = await db.execute(select(ClinicInfo))
        rows = res.scalars().all()
        data = {row.key: row.value for row in rows}
        try:
            redis = get_redis()
            await redis.set(CACHE_KEY, json.dumps(data), ex=CACHE_TTL_SECONDS)
        except Exception:
            pass

    if topic == "all":
        return data
    if topic == "contact":
        return {k: v for k, v in data.items() if k in ("phone", "location")}
    return {k: v for k, v in data.items() if k == topic}
