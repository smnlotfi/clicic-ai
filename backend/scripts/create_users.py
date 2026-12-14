"""Create a PostgreSQL superuser, one doctor and one patient. Safe to re-run (resets passwords)."""

import asyncio
import secrets
import uuid
from datetime import time

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.clinic import Doctor, Patient, User, WorkingHour

SUPERUSER = "clinic_admin"
DOCTOR = ("doctor@clinic.local", "DoctorDemo!2026")
PATIENT = ("patient@clinic.local", "PatientDemo!2026")


async def upsert_user(db: AsyncSession, email: str, password: str, role: str, name: str) -> User:
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        user = User(id=uuid.uuid4(), email=email, role=role, full_name=name)
        db.add(user)
    user.password_hash = hash_password(password)
    await db.flush()
    return user


async def main() -> None:
    settings = get_settings()
    # The migration (owner) connection: it may create roles and is not limited by RLS
    engine = create_async_engine(settings.DATABASE_MIGRATION_URL or settings.DATABASE_URL)
    su_password = secrets.token_hex(16)

    async with AsyncSession(engine) as db:
        exists = await db.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": SUPERUSER}
        )
        verb = "ALTER" if exists.first() else "CREATE"
        # Role DDL takes no bind parameters; both values are generated here, not user input
        await db.execute(text(f"{verb} ROLE {SUPERUSER} LOGIN SUPERUSER PASSWORD '{su_password}'"))

        user = await upsert_user(db, *DOCTOR, "doctor", "Dr. Demo")
        doctor = (await db.execute(select(Doctor).where(Doctor.user_id == user.id))).scalar_one_or_none()
        if doctor is None:
            doctor = Doctor(id=uuid.uuid4(), user_id=user.id, specialty="General", slot_minutes=30)
            db.add(doctor)
            await db.flush()
            for weekday in range(7):
                db.add(WorkingHour(id=uuid.uuid4(), doctor_id=doctor.id, weekday=weekday,
                                   start_time=time(9, 0), end_time=time(17, 0)))

        user = await upsert_user(db, *PATIENT, "patient", "Demo Patient")
        if (await db.execute(select(Patient.id).where(Patient.user_id == user.id))).first() is None:
            db.add(Patient(id=uuid.uuid4(), user_id=user.id))

        await db.commit()
    await engine.dispose()

    # The doctor list is cached; drop it so the new doctor shows up immediately
    try:
        from app.core.redis import close_redis, get_redis

        await get_redis().delete("cache:doctors:all")
        await close_redis()
    except Exception:
        print("(Redis unreachable: the new doctor appears within 5 minutes)")

    print(f"DB superuser : {SUPERUSER} / {su_password}")
    print(f"Doctor       : {DOCTOR[0]} / {DOCTOR[1]}")
    print(f"Patient      : {PATIENT[0]} / {PATIENT[1]}")


if __name__ == "__main__":
    asyncio.run(main())