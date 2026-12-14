import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.clinic import Appointment, Doctor, TimeBlock, WorkingHour
from app.services.exceptions import NotFoundError


async def get_available_slots(
    db: AsyncSession,
    doctor_id: uuid.UUID,
    date_from: date,
    date_to: date,
    *,
    max_slots: int = 50,
) -> list[tuple[datetime, datetime]]:
    settings = get_settings()
    tz = ZoneInfo(settings.CLINIC_TIMEZONE)

    doc_res = await db.execute(select(Doctor).where(Doctor.id == doctor_id))
    doctor = doc_res.scalar_one_or_none()
    if doctor is None:
        raise NotFoundError("Doctor not found")

    wh_res = await db.execute(select(WorkingHour).where(WorkingHour.doctor_id == doctor_id))
    wh_by_day: dict[int, list[WorkingHour]] = {}
    for wh in wh_res.scalars().all():
        wh_by_day.setdefault(wh.weekday, []).append(wh)

    range_start = datetime.combine(date_from, time.min, tzinfo=tz).astimezone(timezone.utc)
    range_end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)

    # Fetch busy intervals from booked appointments and time_blocks in one window
    appt_res = await db.execute(
        select(func.lower(Appointment.during), func.upper(Appointment.during)).where(
            Appointment.doctor_id == doctor_id,
            Appointment.status == "booked",
            Appointment.during.op("&&")(func.tstzrange(range_start, range_end, "[)")),
        )
    )
    block_res = await db.execute(
        select(func.lower(TimeBlock.during), func.upper(TimeBlock.during)).where(
            TimeBlock.doctor_id == doctor_id,
            TimeBlock.during.op("&&")(func.tstzrange(range_start, range_end, "[)")),
        )
    )
    busy: list[tuple[datetime, datetime]] = [(r[0], r[1]) for r in appt_res.all()] + [
        (r[0], r[1]) for r in block_res.all()
    ]

    now_utc = datetime.now(timezone.utc)
    max_utc = now_utc + timedelta(days=settings.MAX_BOOKING_DAYS_AHEAD)
    step = timedelta(minutes=doctor.slot_minutes)
    slots: list[tuple[datetime, datetime]] = []

    current_day = date_from
    while current_day <= date_to and len(slots) < max_slots:
        for wh in wh_by_day.get(current_day.weekday(), []):
            cur_local = datetime.combine(current_day, wh.start_time, tzinfo=tz)
            end_local = datetime.combine(current_day, wh.end_time, tzinfo=tz)
            while cur_local + step <= end_local and len(slots) < max_slots:
                s_utc = cur_local.astimezone(timezone.utc)
                e_utc = (cur_local + step).astimezone(timezone.utc)
                if s_utc > now_utc and e_utc <= max_utc:
                    overlaps = any(s_utc < b_end and e_utc > b_start for b_start, b_end in busy)
                    if not overlaps:
                        slots.append((s_utc, e_utc))
                cur_local += step
        current_day += timedelta(days=1)

    return slots
