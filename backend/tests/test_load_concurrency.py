import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.db import AsyncSessionLocal, set_rls_context
from app.core.deps import Principal
from app.main import app
from app.services import appointments as appt_service
from app.services.exceptions import ConflictError
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


def _future_slot(days: int = 5, hour: int = 10) -> datetime:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(
        hour=hour, minute=0, second=0, microsecond=0
    )


@pytest.mark.asyncio
async def test_concurrent_booking_allows_only_one_winner():
    doc = await create_test_doctor(f"conc-d-{uuid.uuid4()}@test.local")
    patients = [
        await create_test_patient(f"conc-p-{i}-{uuid.uuid4()}@test.local")
        for i in range(6)
    ]
    slot = _future_slot(days=6, hour=11)

    async def attempt(pat: dict) -> str:
        principal = Principal(
            user_id=pat["user_id"],
            role="patient",
            full_name="Concurrent Patient",
            patient_id=pat["patient_id"],
        )
        async with AsyncSessionLocal() as db:
            await set_rls_context(db, user_id=pat["user_id"], role="patient")
            try:
                await appt_service.book_appointment(
                    db, principal, doctor_id=doc["doctor_id"], start_time=slot, reason="Race test"
                )
                return "booked"
            except ConflictError:
                return "conflict"

    try:
        outcomes = await asyncio.gather(*(attempt(p) for p in patients))
        assert outcomes.count("booked") == 1
        assert outcomes.count("conflict") == len(patients) - 1
    finally:
        await cleanup_users(doc["user_id"], *(p["user_id"] for p in patients))


@pytest.mark.asyncio
async def test_concurrent_idempotent_booking_requests():
    doc = await create_test_doctor(f"idem-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"idem-p-{uuid.uuid4()}@test.local")
    slot = _future_slot(days=7, hour=12)
    idem_key = f"race-idem-{uuid.uuid4()}"

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://localhost") as ac:
            r_login = await ac.post(
                "/auth/login", json={"email": pat["email"], "password": "StrongPass!2026"}
            )
            assert r_login.status_code == 200
            csrf = ac.cookies.get("csrf_token")
            assert csrf

            async def fire():
                return await ac.post(
                    "/appointments",
                    headers={"X-CSRF-Token": csrf, "Idempotency-Key": idem_key},
                    json={
                        "doctor_id": str(doc["doctor_id"]),
                        "start_time": slot.isoformat(),
                        "reason": "Idempotency race",
                    },
                )

            responses = await asyncio.gather(*(fire() for _ in range(4)))
            statuses = [r.status_code for r in responses]
            assert all(s in (200, 201) for s in statuses), statuses
            ids = {r.json()["id"] for r in responses}
            assert len(ids) == 1
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])
