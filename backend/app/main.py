import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.admin_metrics import router as admin_metrics_router
from app.api.appointments import router as appointments_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.doctor import router as doctor_router
from app.api.health import router as health_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import configure_logging
from app.core.metrics import router as metrics_router
from app.core.middleware import setup_middlewares
from app.core.redis import close_redis
from app.notifications.reminders import reminder_worker_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop_event = asyncio.Event()
    reminder_task = None
    if get_settings().ENVIRONMENT != "test":
        reminder_task = asyncio.create_task(reminder_worker_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if reminder_task is not None:
            reminder_task.cancel()
        await close_redis()
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    docs_url = None if settings.ENVIRONMENT == "production" else "/docs"
    redoc_url = None if settings.ENVIRONMENT == "production" else "/redoc"
    openapi_url = None if settings.ENVIRONMENT == "production" else "/openapi.json"

    app = FastAPI(
        title=settings.APP_NAME,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    setup_middlewares(app, settings)
    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(auth_router)
    app.include_router(appointments_router)
    app.include_router(doctor_router)
    app.include_router(admin_metrics_router)
    app.include_router(chat_router)
    app.include_router(webhooks_router)
    return app


app = create_app()
