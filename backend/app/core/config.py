from functools import lru_cache
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Smart Clinic AI"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    CLINIC_TIMEZONE: str = "Asia/Tehran"
    EMERGENCY_NUMBER: str = "115"
    LOG_LEVEL: str = "INFO"
    LOG_LLM_PAYLOADS: bool = False

    # Security
    JWT_SECRET: str = "dev-only-insecure-secret-change-in-production-32bytes"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALLOWED_HOSTS: str = "localhost,127.0.0.1,backend,testserver"
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    MAX_REQUEST_BODY_BYTES: int = 65536

    # Encryption
    DATA_ENCRYPTION_KEYS: str = "k1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    ACTIVE_ENCRYPTION_KEY_ID: str = "k1"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://clinic_app:clinic_app_dev_pass@localhost:5432/clinic_ai"
    DATABASE_MIGRATION_URL: str = ""
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_STATEMENT_TIMEOUT_MS: int = 10000
    DB_LOCK_TIMEOUT_MS: int = 3000

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # Business rules & background jobs
    CANCELLATION_MIN_HOURS: int = 24
    MAX_BOOKING_DAYS_AHEAD: int = 60
    MESSAGE_RETENTION_DAYS: int = 90
    REMINDER_INTERVAL_SECONDS: int = 300
    TELEGRAM_WEBHOOK_SECRET: str = "dev-telegram-webhook-secret"

    # LLM Provider credentials
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_FALLBACK_BASE_URL: str = ""
    LLM_FALLBACK_API_KEY: str = ""

    # LLM Models per role
    LLM_MODEL_AGENT: str = "openai/gpt-4o-mini"
    LLM_MODEL_GUARD: str = "openai/gpt-4o-mini"
    LLM_MODEL_SUMMARY: str = "openai/gpt-4o-mini"
    LLM_MODEL_AGENT_FALLBACK: str = "openai/gpt-4o"
    LLM_MODEL_GUARD_FALLBACK: str = "openai/gpt-4o-mini"
    LLM_MODEL_SUMMARY_FALLBACK: str = "openai/gpt-4o-mini"

    LLM_TIMEOUT_SECONDS: int = 20
    DAILY_COST_CAP_USD_PER_USER: float = 1.0
    DAILY_COST_CAP_USD_GLOBAL: float = 20.0

    @field_validator("CLINIC_TIMEZONE")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        ZoneInfo(v)
        return v

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.ENVIRONMENT == "production":
            if len(self.JWT_SECRET.encode("utf-8")) < 32 or "dev-only" in self.JWT_SECRET:
                raise ValueError("JWT_SECRET must be at least 32 bytes and non-default in production")
            if "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=" in self.DATA_ENCRYPTION_KEYS:
                raise ValueError("DATA_ENCRYPTION_KEYS must not use the dev placeholder in production")
        return self

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.ALLOWED_HOSTS.split(",") if h.strip()]

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    def get_llm_deployment(
        self, role: Literal["agent", "guard", "summary"], *, fallback: bool = False
    ) -> dict[str, Any]:
        suffix = "_FALLBACK" if fallback else ""
        model = getattr(self, f"LLM_MODEL_{role.upper()}{suffix}")
        if fallback:
            base_url = self.LLM_FALLBACK_BASE_URL or self.LLM_BASE_URL or None
            api_key = self.LLM_FALLBACK_API_KEY or self.LLM_API_KEY or None
        else:
            base_url = self.LLM_BASE_URL or None
            api_key = self.LLM_API_KEY or None

        params: dict[str, Any] = {"model": model, "timeout": self.LLM_TIMEOUT_SECONDS}
        if base_url:
            params["api_base"] = base_url
        if api_key:
            params["api_key"] = api_key
        return params


@lru_cache
def get_settings() -> Settings:
    return Settings()
