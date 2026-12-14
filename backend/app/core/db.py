import uuid
from collections.abc import AsyncGenerator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import get_settings


def build_engine() -> AsyncEngine:
    settings = get_settings()
    return create_async_engine(
        settings.DATABASE_URL,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        connect_args={
            "server_settings": {
                "statement_timeout": str(settings.DB_STATEMENT_TIMEOUT_MS),
                "lock_timeout": str(settings.DB_LOCK_TIMEOUT_MS),
            }
        },
    )


engine = build_engine()
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


_RLS_SQL = text(
    "SELECT set_config('app.user_id', :uid, true), set_config('app.role', :role, true)"
)


@event.listens_for(Session, "after_begin")
def _reapply_rls_context(session, transaction, connection) -> None:
    """set_config(..., true) is transaction-local, so re-apply it after every commit."""
    params = session.info.get("rls")
    if params:
        connection.execute(_RLS_SQL, params)


async def set_rls_context(db: AsyncSession, *, user_id: uuid.UUID | None, role: str) -> None:
    params = {"uid": str(user_id) if user_id else "", "role": role}
    db.info["rls"] = params
    await db.execute(_RLS_SQL, params)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
