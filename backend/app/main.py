from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import configure_logging
from app.core.metrics import router as metrics_router
from app.core.middleware import setup_middlewares
from app.core.redis import close_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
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
    return app


app = create_app()
