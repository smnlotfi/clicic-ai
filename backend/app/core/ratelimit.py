import asyncio
import logging
import time
from collections import defaultdict, deque
from fastapi import HTTPException, Request, status

from app.core.metrics import RATE_LIMIT_REJECTIONS_TOTAL
from app.core.redis import get_redis

logger = logging.getLogger(__name__)

# Atomic sliding window Lua script
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = 1
    if #oldest >= 2 then
        retry_after = math.max(1, math.ceil((tonumber(oldest[2]) + window - now) / 1000))
    end
    return {0, retry_after}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0}
"""

_local_windows: dict[str, deque[float]] = defaultdict(deque)
_local_lock = asyncio.Lock()


async def check_rate_limit(scope: str, identifier: str, limit: int, window_seconds: int) -> None:
    key = f"rl:{scope}:{identifier}"
    now_ms = int(time.time() * 1000)
    window_ms = window_seconds * 1000
    member = f"{now_ms}:{id(key)}:{time.perf_counter_ns()}"

    try:
        redis = get_redis()
        allowed, retry_after = await redis.eval(
            _SLIDING_WINDOW_LUA, 1, key, now_ms, window_ms, limit, member
        )
        if int(allowed) == 0:
            RATE_LIMIT_REJECTIONS_TOTAL.labels(scope=scope).inc()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(int(retry_after))},
            )
        return
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Redis unavailable for rate limiting (%s); degrading to in-process limiter", type(exc).__name__)

    # In-process fallback (never fail open silently)
    now_s = time.monotonic()
    async with _local_lock:
        dq = _local_windows[key]
        cutoff = now_s - window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            retry_after = max(1, int(dq[0] + window_seconds - now_s) + 1)
            RATE_LIMIT_REJECTIONS_TOTAL.labels(scope=scope).inc()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        dq.append(now_s)


def get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit_ip(scope: str, limit: int, window_seconds: int = 60):
    async def _dep(request: Request) -> None:
        await check_rate_limit(scope, get_client_ip(request), limit, window_seconds)

    return _dep


# Login failure lockout helpers (10 failures in 15 min -> 15 min lockout)
_local_lockouts: dict[str, tuple[int, float]] = {}


async def is_email_locked(email: str) -> bool:
    key = f"auth:lockout:{email.lower()}"
    try:
        redis = get_redis()
        return bool(await redis.exists(key))
    except Exception:
        entry = _local_lockouts.get(key)
        if entry and entry[1] > time.monotonic():
            return entry[0] >= 10
        return False


async def record_failed_login(email: str) -> None:
    fail_key = f"auth:fail:{email.lower()}"
    lock_key = f"auth:lockout:{email.lower()}"
    try:
        redis = get_redis()
        count = await redis.incr(fail_key)
        if count == 1:
            await redis.expire(fail_key, 900)
        if count >= 10:
            await redis.set(lock_key, "1", ex=900)
    except Exception:
        count, exp = _local_lockouts.get(lock_key, (0, time.monotonic() + 900))
        if exp < time.monotonic():
            count = 0
            exp = time.monotonic() + 900
        _local_lockouts[lock_key] = (count + 1, exp)


async def clear_failed_logins(email: str) -> None:
    fail_key = f"auth:fail:{email.lower()}"
    lock_key = f"auth:lockout:{email.lower()}"
    try:
        redis = get_redis()
        await redis.delete(fail_key, lock_key)
    except Exception:
        _local_lockouts.pop(lock_key, None)


def reset_local_rate_limits() -> None:
    """Helper for tests."""
    _local_windows.clear()
    _local_lockouts.clear()
