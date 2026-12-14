import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import Settings
from app.core.db import AsyncSessionLocal, set_rls_context
from app.core.logging import redact_pii


def test_pii_redaction_filter():
    raw = "Contact ali@example.com or +989121234567 with Bearer eyJhbGciOiJIUzI1NiJ9.abc.def"
    cleaned = redact_pii(raw)
    assert "ali@example.com" not in cleaned
    assert "+989121234567" not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned


def test_production_secret_validation():
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", JWT_SECRET="short")

    with pytest.raises(ValueError):
        Settings(
            ENVIRONMENT="production",
            JWT_SECRET="a" * 40,
            DATA_ENCRYPTION_KEYS="k1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        )


def test_llm_deployment_resolution():
    s = Settings(
        LLM_BASE_URL="https://primary.example/v1",
        LLM_API_KEY="sk-primary",
        LLM_FALLBACK_BASE_URL="https://fallback.example/v1",
        LLM_FALLBACK_API_KEY="sk-fallback",
        LLM_MODEL_AGENT="openai/gpt-4o-mini",
        LLM_MODEL_AGENT_FALLBACK="openai/gpt-4o",
    )
    p = s.get_llm_deployment("agent", fallback=False)
    f = s.get_llm_deployment("agent", fallback=True)
    assert p["api_base"] == "https://primary.example/v1"
    assert p["api_key"] == "sk-primary"
    assert p["model"] == "openai/gpt-4o-mini"
    assert f["api_base"] == "https://fallback.example/v1"
    assert f["api_key"] == "sk-fallback"
    assert f["model"] == "openai/gpt-4o"


@pytest.mark.asyncio
async def test_db_constraints_overlap_past_and_cancelled():
    """Requires running PostgreSQL with migration 0001 applied."""
    async with AsyncSessionLocal() as db:
        await set_rls_context(db, user_id=None, role="system")
        doc_user_id = uuid.uuid4()
        pat_user_id = uuid.uuid4()
        doc_id = uuid.uuid4()
        pat_id = uuid.uuid4()

        await db.execute(
            text(
                "INSERT INTO users (id, email, password_hash, role, full_name) "
                "VALUES (:id, :email, 'hash', 'doctor', 'Test Doc')"
            ),
            {"id": doc_user_id, "email": f"doc-{doc_user_id}@test.local"},
        )
        await db.execute(
            text(
                "INSERT INTO users (id, email, password_hash, role, full_name) "
                "VALUES (:id, :email, 'hash', 'patient', 'Test Pat')"
            ),
            {"id": pat_user_id, "email": f"pat-{pat_user_id}@test.local"},
        )
        await db.execute(
            text("INSERT INTO doctors (id, user_id, specialty) VALUES (:id, :uid, 'General')"),
            {"id": doc_id, "uid": doc_user_id},
        )
        await db.execute(
            text("INSERT INTO patients (id, user_id) VALUES (:id, :uid)"),
            {"id": pat_id, "uid": pat_user_id},
        )
        await db.commit()

        now = datetime.now(timezone.utc)
        future_start = now + timedelta(days=5)
        future_end = future_start + timedelta(minutes=30)

        appt1_id = uuid.uuid4()
        await db.execute(
            text(
                "INSERT INTO appointments (id, doctor_id, patient_id, during, status) "
                "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked')"
            ),
            {"id": appt1_id, "doc": doc_id, "pat": pat_id, "s": future_start, "e": future_end},
        )
        await db.commit()

        with pytest.raises(IntegrityError):
            await db.execute(
                text(
                    "INSERT INTO appointments (id, doctor_id, patient_id, during, status) "
                    "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked')"
                ),
                {
                    "id": uuid.uuid4(),
                    "doc": doc_id,
                    "pat": pat_id,
                    "s": future_start + timedelta(minutes=15),
                    "e": future_end + timedelta(minutes=15),
                },
            )
            await db.commit()
        await db.rollback()

        with pytest.raises(DBAPIError, match="cannot book in the past"):
            await db.execute(
                text(
                    "INSERT INTO appointments (id, doctor_id, patient_id, during, status) "
                    "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked')"
                ),
                {
                    "id": uuid.uuid4(),
                    "doc": doc_id,
                    "pat": pat_id,
                    "s": now - timedelta(hours=2),
                    "e": now - timedelta(hours=1),
                },
            )
            await db.commit()
        await db.rollback()

        await db.execute(
            text("UPDATE appointments SET status = 'cancelled' WHERE id = :id"),
            {"id": appt1_id},
        )
        await db.execute(
            text(
                "INSERT INTO appointments (id, doctor_id, patient_id, during, status) "
                "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked')"
            ),
            {"id": uuid.uuid4(), "doc": doc_id, "pat": pat_id, "s": future_start, "e": future_end},
        )
        await db.commit()

        await db.execute(text("DELETE FROM users WHERE id IN (:u1, :u2)"), {"u1": doc_user_id, "u2": pat_user_id})
        await db.commit()
