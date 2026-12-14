import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.crypto import decrypt_text, encrypt_text
from app.core.deps import Principal
from app.core.metrics import BOOKING_CONFLICTS_TOTAL
from app.models.clinic import Appointment, AppointmentSummary, Doctor, Patient, WorkingHour
from app.services.exceptions import (
    BookingHorizonError,
    CancellationPolicyError,
    ConflictError,
    DoctorUnavailableError,
    NotFoundError,
    PastBookingError,
    SlotTakenError,
)


def _map_db_error(exc: Exception) -> None:
    orig = getattr(exc, "orig", exc)
    pgcode = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    msg = str(orig).lower()

    if pgcode == "23P01" or "no_doctor_overlap" in msg or "exclusion" in msg:
        BOOKING_CONFLICTS_TOTAL.labels(reason="slot_taken").inc()
        raise SlotTakenError("Requested time slot is already booked") from exc
    if pgcode == "P0001" or "cannot book in the past" in msg:
        BOOKING_CONFLICTS_TOTAL.labels(reason="past_booking").inc()
        raise PastBookingError("Cannot book an appointment in the past") from exc
    if pgcode == "P0002" or "doctor unavailable" in msg:
        BOOKING_CONFLICTS_TOTAL.labels(reason="doctor_unavailable").inc()
        raise DoctorUnavailableError("Doctor is unavailable during the requested time") from exc


async def _validate_working_hours(
    db: AsyncSession, doctor: Doctor, start_utc: datetime, end_utc: datetime
) -> None:
    settings = get_settings()
    tz = ZoneInfo(settings.CLINIC_TIMEZONE)
    start_local = start_utc.astimezone(tz)
    end_local = end_utc.astimezone(tz)

    if start_local.date() != end_local.date():
        raise DoctorUnavailableError("Appointment must fall within a single day's working hours")

    wh_res = await db.execute(
        select(WorkingHour).where(
            WorkingHour.doctor_id == doctor.id,
            WorkingHour.weekday == start_local.weekday(),
        )
    )
    hours = wh_res.scalars().all()
    if end_utc - start_utc != timedelta(minutes=doctor.slot_minutes):
        raise DoctorUnavailableError("Appointment duration must match doctor slot length")

    def _mins(t) -> int:
        return t.hour * 60 + t.minute

    in_hours = any(
        wh.start_time <= start_local.time()
        and end_local.time() <= wh.end_time
        and start_local.second == 0
        and start_local.microsecond == 0
        and (_mins(start_local.time()) - _mins(wh.start_time)) % doctor.slot_minutes == 0
        for wh in hours
    )
    if not in_hours:
        raise DoctorUnavailableError("Requested time is outside the doctor's working hours or slot grid")


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        settings = get_settings()
        return dt.replace(tzinfo=ZoneInfo(settings.CLINIC_TIMEZONE)).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _ensure_outside_notice_window(start_utc: datetime, what: str) -> None:
    hours = get_settings().CANCELLATION_MIN_HOURS
    if start_utc - datetime.now(timezone.utc) <= timedelta(hours=hours):
        raise CancellationPolicyError(f"{what} must be made at least {hours} hours in advance")


async def validate_new_slot(
    db: AsyncSession, doctor: Doctor, start_utc: datetime
) -> None:
    """Early, friendly checks for proposals. The DB constraints remain the final guard."""
    end_utc = start_utc + timedelta(minutes=doctor.slot_minutes)
    now_utc = datetime.now(timezone.utc)
    if start_utc <= now_utc:
        raise PastBookingError("Cannot book in the past")
    if start_utc > now_utc + timedelta(days=get_settings().MAX_BOOKING_DAYS_AHEAD):
        raise BookingHorizonError("Requested date is too far in the future")
    await _validate_working_hours(db, doctor, start_utc, end_utc)
    busy = await db.execute(
        text("SELECT 1 FROM get_doctor_busy_ranges(:d, :s, :e) LIMIT 1"),
        {"d": doctor.id, "s": start_utc, "e": end_utc},
    )
    if busy.first() is not None:
        raise SlotTakenError("Requested time slot is not available")


async def get_own_active_appointment(
    db: AsyncSession, principal: Principal, appointment_id: uuid.UUID
) -> tuple[Appointment, datetime]:
    res = await db.execute(
        select(Appointment, func.lower(Appointment.during)).where(
            Appointment.id == appointment_id,
            Appointment.patient_id == principal.patient_id,
        )
    )
    row = res.first()
    if row is None:
        raise NotFoundError("Appointment not found")
    if row[0].status != "booked":
        raise ConflictError("Appointment is not active")
    _ensure_outside_notice_window(row[1], "Changes")
    return row[0], row[1]


async def book_appointment(
    db: AsyncSession,
    principal: Principal,
    *,
    doctor_id: uuid.UUID,
    start_time: datetime,
    reason: str | None = None,
    created_via: str = "web",
) -> dict:
    if principal.patient_id is None:
        raise NotFoundError("Patient profile not found")

    doc_res = await db.execute(
        select(Doctor).options(selectinload(Doctor.user)).where(Doctor.id == doctor_id)
    )
    doctor = doc_res.scalar_one_or_none()
    if doctor is None:
        raise NotFoundError("Doctor not found")

    settings = get_settings()
    start_utc = _normalize_utc(start_time)
    end_utc = start_utc + timedelta(minutes=doctor.slot_minutes)
    now_utc = datetime.now(timezone.utc)

    if start_utc <= now_utc:
        raise PastBookingError("Cannot book an appointment in the past")
    if start_utc > now_utc + timedelta(days=settings.MAX_BOOKING_DAYS_AHEAD):
        raise BookingHorizonError(
            f"Cannot book more than {settings.MAX_BOOKING_DAYS_AHEAD} days in advance"
        )

    await _validate_working_hours(db, doctor, start_utc, end_utc)

    enc_reason, key_id = encrypt_text(reason)
    appt_id = uuid.uuid4()
    appt = Appointment(
        id=appt_id,
        doctor_id=doctor.id,
        patient_id=principal.patient_id,
        during=func.tstzrange(start_utc, end_utc, "[)"),
        status="booked",
        reason=enc_reason,
        reason_key_id=key_id,
        created_via=created_via,
    )
    try:
        # Savepoint: a conflict must not discard the caller's transaction (e.g. the agent run)
        async with db.begin_nested():
            db.add(appt)
        await db.commit()
    except (IntegrityError, DBAPIError) as exc:
        _map_db_error(exc)
        raise

    return {
        "id": appt_id,
        "doctor_id": doctor.id,
        "doctor_name": doctor.user.full_name,
        "patient_id": principal.patient_id,
        "patient_name": principal.full_name,
        "start_time": start_utc,
        "end_time": end_utc,
        "status": "booked",
        "reason": reason,
        "created_via": created_via,
    }


async def reschedule_appointment(
    db: AsyncSession,
    principal: Principal,
    *,
    appointment_id: uuid.UUID,
    new_start_time: datetime,
) -> dict:
    if principal.patient_id is None:
        raise NotFoundError("Appointment not found")

    res = await db.execute(
        select(
            Appointment,
            func.lower(Appointment.during).label("s"),
            func.upper(Appointment.during).label("e"),
        ).where(
            Appointment.id == appointment_id,
            Appointment.patient_id == principal.patient_id,
        )
    )
    row = res.first()
    if row is None:
        raise NotFoundError("Appointment not found")
    appt: Appointment = row[0]
    if appt.status != "booked":
        raise ConflictError("Only active booked appointments can be rescheduled")
    # Same notice period as cancellation, otherwise "reschedule then cancel" bypasses the policy
    _ensure_outside_notice_window(row[1], "Changes")

    doc_res = await db.execute(
        select(Doctor).options(selectinload(Doctor.user)).where(Doctor.id == appt.doctor_id)
    )
    doctor = doc_res.scalar_one()

    settings = get_settings()
    start_utc = _normalize_utc(new_start_time)
    end_utc = start_utc + timedelta(minutes=doctor.slot_minutes)
    now_utc = datetime.now(timezone.utc)

    if start_utc <= now_utc:
        raise PastBookingError("Cannot reschedule to the past")
    if start_utc > now_utc + timedelta(days=settings.MAX_BOOKING_DAYS_AHEAD):
        raise BookingHorizonError(
            f"Cannot book more than {settings.MAX_BOOKING_DAYS_AHEAD} days in advance"
        )

    await _validate_working_hours(db, doctor, start_utc, end_utc)

    try:
        async with db.begin_nested():
            appt.during = func.tstzrange(start_utc, end_utc, "[)")
        await db.commit()
    except (IntegrityError, DBAPIError) as exc:
        _map_db_error(exc)
        raise

    return {
        "id": appt.id,
        "doctor_id": doctor.id,
        "doctor_name": doctor.user.full_name,
        "patient_id": appt.patient_id,
        "patient_name": principal.full_name,
        "start_time": start_utc,
        "end_time": end_utc,
        "status": appt.status,
        "reason": decrypt_text(appt.reason, appt.reason_key_id),
        "created_via": appt.created_via,
    }


async def cancel_appointment(
    db: AsyncSession,
    principal: Principal,
    *,
    appointment_id: uuid.UUID,
) -> dict:
    if principal.patient_id is None:
        raise NotFoundError("Appointment not found")

    res = await db.execute(
        select(
            Appointment,
            func.lower(Appointment.during).label("s"),
            func.upper(Appointment.during).label("e"),
        ).where(
            Appointment.id == appointment_id,
            Appointment.patient_id == principal.patient_id,
        )
    )
    row = res.first()
    if row is None:
        raise NotFoundError("Appointment not found")

    appt: Appointment = row[0]
    start_utc: datetime = row[1]
    end_utc: datetime = row[2]
    if appt.status != "booked":
        raise ConflictError("Appointment is already cancelled or completed")

    _ensure_outside_notice_window(start_utc, "Cancellations")

    appt.status = "cancelled"
    await db.commit()

    return {
        "id": appt.id,
        "doctor_id": appt.doctor_id,
        "patient_id": appt.patient_id,
        "start_time": start_utc,
        "end_time": end_utc,
        "status": "cancelled",
        "reason": decrypt_text(appt.reason, appt.reason_key_id),
        "created_via": appt.created_via,
    }


async def list_for_patient(
    db: AsyncSession,
    principal: Principal,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    if principal.patient_id is None:
        return []
    res = await db.execute(
        select(
            Appointment,
            func.lower(Appointment.during),
            func.upper(Appointment.during),
            Doctor,
        )
        .join(Doctor, Doctor.id == Appointment.doctor_id)
        .options(selectinload(Doctor.user))
        .where(Appointment.patient_id == principal.patient_id)
        .order_by(func.lower(Appointment.during).desc())
        .limit(limit)
        .offset(offset)
    )
    out = []
    for appt, s, e, doc in res.all():
        out.append(
            {
                "id": appt.id,
                "doctor_id": appt.doctor_id,
                "doctor_name": doc.user.full_name,
                "patient_id": appt.patient_id,
                "patient_name": principal.full_name,
                "start_time": s,
                "end_time": e,
                "status": appt.status,
                "reason": decrypt_text(appt.reason, appt.reason_key_id),
                "created_via": appt.created_via,
            }
        )
    return out


async def list_for_doctor(
    db: AsyncSession,
    principal: Principal,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    if principal.doctor_id is None:
        return []
    res = await db.execute(
        select(
            Appointment,
            func.lower(Appointment.during),
            func.upper(Appointment.during),
            Patient,
        )
        .join(Patient, Patient.id == Appointment.patient_id)
        .options(selectinload(Patient.user))
        .where(
            Appointment.doctor_id == principal.doctor_id,
            Appointment.status == "booked",
            func.upper(Appointment.during) >= datetime.now(timezone.utc),
        )
        .order_by(func.lower(Appointment.during).asc())
        .limit(limit)
        .offset(offset)
    )
    out = []
    for appt, s, e, pat in res.all():
        out.append(
            {
                "id": appt.id,
                "doctor_id": appt.doctor_id,
                "doctor_name": principal.full_name,
                "patient_id": appt.patient_id,
                "patient_name": pat.user.full_name,
                "start_time": s,
                "end_time": e,
                "status": appt.status,
                "reason": decrypt_text(appt.reason, appt.reason_key_id),
                "created_via": appt.created_via,
            }
        )
    return out


async def get_summary_for_doctor(
    db: AsyncSession,
    principal: Principal,
    *,
    appointment_id: uuid.UUID,
) -> dict:
    if principal.doctor_id is None:
        raise NotFoundError("Summary not found")

    res = await db.execute(
        select(AppointmentSummary)
        .join(Appointment, Appointment.id == AppointmentSummary.appointment_id)
        .where(
            Appointment.id == appointment_id,
            Appointment.doctor_id == principal.doctor_id,
        )
    )
    summary = res.scalar_one_or_none()
    if summary is None:
        raise NotFoundError("Summary not found")

    return {
        "appointment_id": summary.appointment_id,
        "summary_text": decrypt_text(summary.summary_text, summary.summary_key_id) or "",
        "model": summary.model,
        "created_at": summary.created_at,
    }
