import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.agent.service import AgentService
from app.channels.telegram import TelegramAdapter
from app.core.config import get_settings
from app.core.db import AsyncSessionLocal, set_rls_context
from app.core.deps import Principal
from app.notifications.logging_provider import LoggingNotificationProvider
from app.notifications.reminders import run_reminder_cycle
from app.services import appointments as appt_service
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


def test_agent_service_has_no_channel_imports():
    import ast, inspect
    import app.agent.service as agent_svc_mod

    tree = ast.parse(inspect.getsource(agent_svc_mod))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert "channels" not in node.module
            assert "app.api" not in node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert "channels" not in alias.name


def test_telegram_adapter_parse_and_verify():
    adapter = TelegramAdapter()
    secret = get_settings().TELEGRAM_WEBHOOK_SECRET
    assert adapter.verify_request(b"{}", {"X-Telegram-Bot-Api-Secret-Token": secret}) is True
    assert adapter.verify_request(b"{}", {"X-Telegram-Bot-Api-Secret-Token": "wrong"}) is False

    inbound = adapter.parse_inbound(
        {"update_id": 1, "message": {"message_id": 42, "from": {"id": 998877}, "text": "سلام نوبت می‌خوام"}},
        {},
    )
    assert inbound.channel == "telegram"
    assert inbound.external_user_id == "998877"
    assert inbound.text == "سلام نوبت می‌خوام"
    assert inbound.message_id == "42"


@pytest.mark.asyncio
async def test_rls_enforced_for_clinic_app_role():
    doc = await create_test_doctor(f"rls-d-{uuid.uuid4()}@test.local")
    pat1 = await create_test_patient(f"rls-p1-{uuid.uuid4()}@test.local")
    pat2 = await create_test_patient(f"rls-p2-{uuid.uuid4()}@test.local")
    p1 = Principal(user_id=pat1["user_id"], role="patient", full_name="P1", patient_id=pat1["patient_id"])
    p2 = Principal(user_id=pat2["user_id"], role="patient", full_name="P2", patient_id=pat2["patient_id"])

    slot1 = (datetime.now(timezone.utc) + timedelta(days=6)).replace(minute=0, second=0, microsecond=0)
    slot2 = slot1 + timedelta(hours=1)

    try:
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat1["user_id"], role="patient")
            a1 = await appt_service.book_appointment(db, p1, doctor_id=doc["doctor_id"], start_time=slot1)
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat2["user_id"], role="patient")
            a2 = await appt_service.book_appointment(db, p2, doctor_id=doc["doctor_id"], start_time=slot2)

        async with AsyncSessionLocal() as db:
            await db.execute(text("SET LOCAL ROLE clinic_app;"))
            # Without session variables -> zero rows
            rows_none = (await db.execute(text("SELECT id FROM appointments"))).all()
            assert len(rows_none) == 0

            # With pat1 session variables -> sees only a1, never a2
            await set_rls_context(db, user_id=pat1["user_id"], role="patient")
            rows_p1 = {r[0] for r in (await db.execute(text("SELECT id FROM appointments"))).all()}
            assert a1["id"] in rows_p1
            assert a2["id"] not in rows_p1
    finally:
        await cleanup_users(doc["user_id"], pat1["user_id"], pat2["user_id"])


@pytest.mark.asyncio
async def test_reminder_job_idempotent_runs_once():
    doc = await create_test_doctor(f"rem-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"rem-p-{uuid.uuid4()}@test.local")
    p = Principal(user_id=pat["user_id"], role="patient", full_name="Rem", patient_id=pat["patient_id"])
    target_slot = datetime.now(timezone.utc) + timedelta(hours=23, minutes=30)

    try:
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat["user_id"], role="patient")
            appt = await appt_service.book_appointment(db, p, doctor_id=doc["doctor_id"], start_time=target_slot)

        provider = LoggingNotificationProvider()
        async with AsyncSessionLocal() as db:
            first_count = await run_reminder_cycle(db, provider)
            assert first_count >= 1

        async with AsyncSessionLocal() as db:
            second_count = await run_reminder_cycle(db, provider)
            assert second_count == 0

        async with AsyncSessionLocal() as db:
            notif_count = (
                await db.execute(
                    text("SELECT count(*) FROM notifications WHERE appointment_id = :id"),
                    {"id": appt["id"]},
                )
            ).scalar_one()
            assert notif_count == 1
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])
