import asyncio
import hashlib
import json
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.deps import Principal, get_current_user, require_patient
from app.core.middleware import error_response
from app.core.redis import get_redis
from app.core.security import verify_csrf
from app.schemas.appointments import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentReschedule,
    DoctorOut,
    SlotOut,
)
from app.services import appointments as appt_service
from app.services import availability as avail_service
from app.services import doctors as doctor_service
from app.services.exceptions import DomainError

router = APIRouter(tags=["appointments"])


@router.get("/doctors", response_model=list[DoctorOut])
async def list_doctors(
    specialty: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: Principal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await doctor_service.list_doctors(db, specialty=specialty, limit=limit, offset=offset)


@router.get("/doctors/{doctor_id}/availability", response_model=list[SlotOut])
async def doctor_availability(
    doctor_id: uuid.UUID,
    date_param: date | None = Query(default=None, alias="date"),
    date_from: date | None = None,
    date_to: date | None = None,
    _: Principal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    start_d = date_from or date_param or date.today()
    end_d = date_to or (date_param if date_param else start_d + timedelta(days=3))
    try:
        slots = await avail_service.get_available_slots(db, doctor_id, start_d, end_d)
        return [SlotOut(start_time=s, end_time=e) for s, e in slots]
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)


@router.get("/appointments", response_model=list[AppointmentOut])
async def my_appointments(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
):
    return await appt_service.list_for_patient(db, principal, limit=limit, offset=offset)


@router.post(
    "/appointments",
    status_code=status.HTTP_201_CREATED,
    response_model=AppointmentOut,
    dependencies=[Depends(verify_csrf)],
)
async def create_appointment(
    body: AppointmentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
):
    idem_redis_key = None
    req_hash = None
    lock_acquired = False
    if idempotency_key:
        req_hash = hashlib.sha256(body.model_dump_json().encode("utf-8")).hexdigest()
        idem_redis_key = f"idem:appt:{principal.user_id}:{idempotency_key}"
        try:
            redis = get_redis()
            lock_acquired = bool(
                await redis.set(
                    idem_redis_key,
                    json.dumps({"status": "pending", "hash": req_hash}),
                    nx=True,
                    ex=60,
                )
            )
            if not lock_acquired:
                for _ in range(15):
                    cached = await redis.get(idem_redis_key)
                    if not cached:
                        break
                    parsed = json.loads(cached)
                    if parsed.get("hash") != req_hash:
                        return error_response(409, "idempotency_conflict", "Idempotency-Key reused with different payload")
                    if parsed.get("status") == "done":
                        return JSONResponse(status_code=status.HTTP_201_CREATED, content=parsed["body"])
                    await asyncio.sleep(0.1)
                return error_response(409, "idempotency_in_progress", "Request with this Idempotency-Key is still in progress")
        except Exception:
            lock_acquired = False

    try:
        created = await appt_service.book_appointment(
            db,
            principal,
            doctor_id=body.doctor_id,
            start_time=body.start_time,
            reason=body.reason,
            created_via="web",
        )
    except DomainError as exc:
        if idem_redis_key and lock_acquired:
            try:
                await get_redis().delete(idem_redis_key)
            except Exception:
                pass
        return error_response(exc.status_code, exc.code, exc.message)
    except Exception:
        if idem_redis_key and lock_acquired:
            try:
                await get_redis().delete(idem_redis_key)
            except Exception:
                pass
        raise

    if idem_redis_key and req_hash and lock_acquired:
        try:
            redis = get_redis()
            serialized = json.loads(AppointmentOut(**created).model_dump_json())
            await redis.set(
                idem_redis_key,
                json.dumps({"status": "done", "hash": req_hash, "body": serialized}),
                ex=86400,
            )
        except Exception:
            pass

    return created


@router.patch(
    "/appointments/{appointment_id}",
    response_model=AppointmentOut,
    dependencies=[Depends(verify_csrf)],
)
async def reschedule_appointment(
    appointment_id: uuid.UUID,
    body: AppointmentReschedule,
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await appt_service.reschedule_appointment(
            db, principal, appointment_id=appointment_id, new_start_time=body.start_time
        )
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)


@router.delete(
    "/appointments/{appointment_id}",
    response_model=AppointmentOut,
    dependencies=[Depends(verify_csrf)],
)
async def cancel_appointment(
    appointment_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
):
    try:
        cancelled = await appt_service.cancel_appointment(db, principal, appointment_id=appointment_id)
        await record_audit(
            db,
            actor_user_id=principal.user_id,
            action="appointment_cancelled",
            resource_type="appointment",
            resource_id=str(appointment_id),
            request=request,
        )
        await db.commit()
        return cancelled
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)
