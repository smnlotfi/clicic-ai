import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.db import AsyncSessionLocal, set_rls_context
from app.core.deps import Principal
from app.services import appointments as appt_service
from app.services import time_blocks as tb_service
from app.services.exceptions import CancellationPolicyError, ConflictError, PastBookingError
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


@pytest.mark.asyncio
async def test_concurrent_booking_race_exactly_one_succeeds():
    doc = await create_test_doctor(f"race-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"race-p-{uuid.uuid4()}@test.local")
    principal = Principal(user_id=pat["user_id"], role="patient", full_name="Race", patient_id=pat["patient_id"])
    slot = (datetime.now(timezone.utc) + timedelta(days=4)).replace(minute=0, second=0, microsecond=0)

    try:
        async def attempt():
            async with AsyncSessionLocal() as db:
                await set_rls_context(db, user_id=pat["user_id"], role="patient")
                try:
                    await appt_service.book_appointment(
                        db, principal, doctor_id=doc["doctor_id"], start_time=slot
                    )
                    return True
                except Exception:
                    return False

        results = await asyncio.gather(*(attempt() for _ in range(20)))
        assert sum(1 for ok in results if ok) == 1
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])


@pytest.mark.asyncio
async def test_past_booking_policy_and_time_block_overlap():
    doc = await create_test_doctor(f"tb-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"tb-p-{uuid.uuid4()}@test.local")
    pat_p = Principal(user_id=pat["user_id"], role="patient", full_name="P", patient_id=pat["patient_id"])
    doc_p = Principal(user_id=doc["user_id"], role="doctor", full_name="D", doctor_id=doc["doctor_id"])

    try:
        # Past booking rejected
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat["user_id"], role="patient")
            with pytest.raises(PastBookingError):
                await appt_service.book_appointment(
                    db, pat_p, doctor_id=doc["doctor_id"], start_time=datetime.now(timezone.utc) - timedelta(hours=2)
                )

        # Book within 24h -> cancellation rejected by policy
        soon = (datetime.now(timezone.utc) + timedelta(hours=3)).replace(minute=0, second=0, microsecond=0)
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat["user_id"], role="patient")
            appt = await appt_service.book_appointment(db, pat_p, doctor_id=doc["doctor_id"], start_time=soon)
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat["user_id"], role="patient")
            with pytest.raises(CancellationPolicyError):
                await appt_service.cancel_appointment(db, pat_p, appointment_id=appt["id"])

        # Doctor cannot create time block overlapping existing booked appointment
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=doc["user_id"], role="doctor")
            with pytest.raises(ConflictError):
                await tb_service.create_time_block(
                    db, doc_p, start_time=soon, end_time=soon + timedelta(minutes=30), reason="Break"
                )
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])
