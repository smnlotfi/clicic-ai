import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.deps import Principal, require_doctor
from app.core.middleware import error_response
from app.core.security import verify_csrf
from app.schemas.appointments import (
    AppointmentOut,
    SummaryOut,
    TimeBlockCreate,
    TimeBlockOut,
    WorkingHourOut,
    WorkingHoursUpdate,
)
from app.services import appointments as appt_service
from app.services import time_blocks as tb_service
from app.services import working_hours as wh_service
from app.services.exceptions import DomainError

router = APIRouter(prefix="/doctor", tags=["doctor"])


@router.get("/appointments", response_model=list[AppointmentOut])
async def doctor_appointments(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    return await appt_service.list_for_doctor(db, principal, limit=limit, offset=offset)


@router.get("/appointments/{appointment_id}/summary", response_model=SummaryOut)
async def appointment_summary(
    appointment_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    try:
        summary = await appt_service.get_summary_for_doctor(
            db, principal, appointment_id=appointment_id
        )
        await record_audit(
            db,
            actor_user_id=principal.user_id,
            action="summary_read",
            resource_type="appointment_summary",
            resource_id=str(appointment_id),
            request=request,
        )
        await db.commit()
        return summary
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)


@router.get("/time-blocks", response_model=list[TimeBlockOut])
async def list_time_blocks(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    return await tb_service.list_time_blocks(db, principal, limit=limit, offset=offset)


@router.post(
    "/time-blocks",
    status_code=status.HTTP_201_CREATED,
    response_model=TimeBlockOut,
    dependencies=[Depends(verify_csrf)],
)
async def create_time_block(
    body: TimeBlockCreate,
    request: Request,
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    try:
        block = await tb_service.create_time_block(
            db, principal, start_time=body.start_time, end_time=body.end_time, reason=body.reason
        )
        await record_audit(
            db,
            actor_user_id=principal.user_id,
            action="time_block_created",
            resource_type="time_block",
            resource_id=str(block["id"]),
            request=request,
        )
        await db.commit()
        return block
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)


@router.delete(
    "/time-blocks/{block_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
async def delete_time_block(
    block_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    try:
        await tb_service.delete_time_block(db, principal, block_id=block_id)
        await record_audit(
            db,
            actor_user_id=principal.user_id,
            action="time_block_deleted",
            resource_type="time_block",
            resource_id=str(block_id),
            request=request,
        )
        await db.commit()
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)


@router.get("/working-hours", response_model=list[WorkingHourOut])
async def list_working_hours(
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    return await wh_service.list_working_hours(db, principal)


@router.put(
    "/working-hours",
    response_model=list[WorkingHourOut],
    dependencies=[Depends(verify_csrf)],
)
async def update_working_hours(
    body: WorkingHoursUpdate,
    request: Request,
    principal: Principal = Depends(require_doctor),
    db: AsyncSession = Depends(get_db),
):
    try:
        updated = await wh_service.replace_working_hours(db, principal, body.items)
        await record_audit(
            db,
            actor_user_id=principal.user_id,
            action="working_hours_updated",
            resource_type="working_hour",
            resource_id=str(principal.doctor_id),
            request=request,
        )
        await db.commit()
        return updated
    except DomainError as exc:
        return error_response(exc.status_code, exc.code, exc.message)
