import uuid
from datetime import time

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.db import AsyncSessionLocal, engine
from app.core.ratelimit import reset_local_rate_limits
from app.core.security import hash_password
from app.main import app
from app.models.clinic import Doctor, Patient, User, WorkingHour


@pytest.fixture(autouse=True)
async def _cleanup_connections():
    reset_local_rate_limits()
    yield
    await engine.dispose()


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as ac:
        yield ac


async def create_test_doctor(email: str, full_name: str = "Dr. Test", specialty: str = "Internal") -> dict:
    async with AsyncSessionLocal() as db:
        uid = uuid.uuid4()
        did = uuid.uuid4()
        db.add(
            User(
                id=uid,
                email=email,
                password_hash=hash_password("StrongPass!2026"),
                role="doctor",
                full_name=full_name,
            )
        )
        await db.flush()
        db.add(Doctor(id=did, user_id=uid, specialty=specialty, slot_minutes=30))
        await db.flush()
        for wd in range(7):
            db.add(
                WorkingHour(
                    id=uuid.uuid4(),
                    doctor_id=did,
                    weekday=wd,
                    start_time=time(0, 0),
                    end_time=time(23, 59),
                )
            )
        await db.commit()
        return {"user_id": uid, "doctor_id": did, "email": email}


async def create_test_patient(email: str, full_name: str = "Pat Test") -> dict:
    async with AsyncSessionLocal() as db:
        uid = uuid.uuid4()
        pid = uuid.uuid4()
        db.add(
            User(
                id=uid,
                email=email,
                password_hash=hash_password("StrongPass!2026"),
                role="patient",
                full_name=full_name,
            )
        )
        await db.flush()
        db.add(Patient(id=pid, user_id=uid))
        await db.commit()
        return {"user_id": uid, "patient_id": pid, "email": email}


async def cleanup_users(*user_ids: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        for uid in user_ids:
            await db.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
        await db.commit()
