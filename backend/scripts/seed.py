import asyncio
import uuid
from datetime import datetime, time, timedelta, timezone

from argon2 import PasswordHasher
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.db import AsyncSessionLocal
from app.models.clinic import ClinicInfo, Doctor, Patient, User, WorkingHour

ph = PasswordHasher()

DEMO_PASSWORD = "ClinicDemo!2026"

DOCTORS_DATA = [
    {
        "email": "dr.sadeghi@clinic.local",
        "full_name": "دکتر مریم صادقی",
        "specialty": "Internal Medicine",
        "slot_minutes": 30,
        "bio": "متخصص بیماری‌های داخلی با ۱۰ سال سابقه",
    },
    {
        "email": "dr.ahmadi@clinic.local",
        "full_name": "دکتر سارا احمدی",
        "specialty": "Cardiology",
        "slot_minutes": 30,
        "bio": "متخصص قلب و عروق",
    },
    {
        "email": "dr.karimi@clinic.local",
        "full_name": "دکتر علیرضا کریمی",
        "specialty": "Neurology",
        "slot_minutes": 30,
        "bio": "متخصص مغز و اعصاب",
    },
]

PATIENTS_DATA = [
    {"email": "ali@patient.local", "full_name": "علی محمدی", "phone": "+989121112233"},
    {"email": "sara@patient.local", "full_name": "سارا رضایی", "phone": "+989124445566"},
]

CLINIC_INFO_DATA = {
    "hours": "Saturday to Wednesday 08:00–20:00, Thursday 09:00–14:00",
    "location": "Tehran, Valiasr St, No. 124, Smart Clinic Building",
    "cancellation_policy": "Appointments can be cancelled free of charge up to 24 hours before the visit.",
    "phone": "+98-21-88001234",
}


async def seed() -> None:
    _ = get_settings()
    pw_hash = ph.hash(DEMO_PASSWORD)

    async with AsyncSessionLocal() as db:
        await db.execute(text("SET LOCAL app.role = 'system'"))
        doctors_created: list[Doctor] = []
        for d in DOCTORS_DATA:
            res = await db.execute(select(User).where(User.email == d["email"]))
            user = res.scalar_one_or_none()
            if user is None:
                user = User(
                    id=uuid.uuid4(),
                    email=d["email"],
                    password_hash=pw_hash,
                    role="doctor",
                    full_name=d["full_name"],
                )
                db.add(user)
                await db.flush()

                doc = Doctor(
                    id=uuid.uuid4(),
                    user_id=user.id,
                    specialty=d["specialty"],
                    slot_minutes=d["slot_minutes"],
                    bio=d["bio"],
                )
                db.add(doc)
                await db.flush()
                for wd in range(0, 5):
                    db.add(
                        WorkingHour(
                            id=uuid.uuid4(),
                            doctor_id=doc.id,
                            weekday=wd,
                            start_time=time(9, 0),
                            end_time=time(17, 0),
                        )
                    )
                doctors_created.append(doc)
            else:
                doc_res = await db.execute(select(Doctor).where(Doctor.user_id == user.id))
                doctors_created.append(doc_res.scalar_one())

        patients_created: list[Patient] = []
        for p in PATIENTS_DATA:
            res = await db.execute(select(User).where(User.email == p["email"]))
            user = res.scalar_one_or_none()
            if user is None:
                user = User(
                    id=uuid.uuid4(),
                    email=p["email"],
                    password_hash=pw_hash,
                    role="patient",
                    full_name=p["full_name"],
                )
                db.add(user)
                await db.flush()
                pat = Patient(id=uuid.uuid4(), user_id=user.id, phone=p["phone"])
                db.add(pat)
                await db.flush()
                patients_created.append(pat)
            else:
                pat_res = await db.execute(select(Patient).where(Patient.user_id == user.id))
                patients_created.append(pat_res.scalar_one())

        admin_res = await db.execute(select(User).where(User.email == "admin@clinic.local"))
        if admin_res.scalar_one_or_none() is None:
            db.add(
                User(
                    id=uuid.uuid4(),
                    email="admin@clinic.local",
                    password_hash=pw_hash,
                    role="admin",
                    full_name="مدیر کلینیک",
                )
            )
            await db.flush()

        for k, v in CLINIC_INFO_DATA.items():
            res = await db.execute(select(ClinicInfo).where(ClinicInfo.key == k))
            if res.scalar_one_or_none() is None:
                db.add(ClinicInfo(id=uuid.uuid4(), key=k, value=v))

        existing_appts = await db.execute(text("SELECT count(*) FROM appointments"))
        if existing_appts.scalar_one() == 0 and doctors_created and patients_created:
            now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
            start1 = now + timedelta(days=2, hours=2)
            start2 = now + timedelta(days=3, hours=4)
            await db.execute(
                text(
                    "INSERT INTO appointments (id, doctor_id, patient_id, during, status, created_via) "
                    "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked', 'web')"
                ),
                {
                    "id": uuid.uuid4(),
                    "doc": doctors_created[0].id,
                    "pat": patients_created[0].id,
                    "s": start1,
                    "e": start1 + timedelta(minutes=30),
                },
            )
            await db.execute(
                text(
                    "INSERT INTO appointments (id, doctor_id, patient_id, during, status, created_via) "
                    "VALUES (:id, :doc, :pat, tstzrange(:s, :e, '[)'), 'booked', 'web')"
                ),
                {
                    "id": uuid.uuid4(),
                    "doc": doctors_created[1].id,
                    "pat": patients_created[1].id,
                    "s": start2,
                    "e": start2 + timedelta(minutes=30),
                },
            )

        await db.commit()

    print("=== Seed completed ===")
    print(f"Demo password for all seeded users: {DEMO_PASSWORD}")
    for d in DOCTORS_DATA:
        print(f"  Doctor : {d['email']} ({d['specialty']})")
    for p in PATIENTS_DATA:
        print(f"  Patient: {p['email']}")


if __name__ == "__main__":
    asyncio.run(seed())
