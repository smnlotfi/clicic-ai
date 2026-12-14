import uuid
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db, set_rls_context
from app.core.ratelimit import check_rate_limit, get_client_ip
from app.core.security import decode_access_token
from app.models.clinic import Doctor, Patient, User


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    role: Literal["patient", "doctor", "admin"]
    full_name: str
    patient_id: uuid.UUID | None = None
    doctor_id: uuid.UUID | None = None


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Principal:
    await check_rate_limit("global_ip", get_client_ip(request), 120, 60)

    token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    claims = decode_access_token(token)
    try:
        user_id = uuid.UUID(claims["sub"])
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    res = await db.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    await set_rls_context(db, user_id=user.id, role=user.role)

    if user.role == "patient":
        pat_res = await db.execute(select(Patient.id).where(Patient.user_id == user.id))
        pat_id = pat_res.scalar_one_or_none()
        return Principal(user_id=user.id, role="patient", full_name=user.full_name, patient_id=pat_id)

    if user.role == "admin":
        return Principal(user_id=user.id, role="admin", full_name=user.full_name)

    doc_res = await db.execute(select(Doctor.id).where(Doctor.user_id == user.id))
    doc_id = doc_res.scalar_one_or_none()
    return Principal(user_id=user.id, role="doctor", full_name=user.full_name, doctor_id=doc_id)


async def require_patient(principal: Principal = Depends(get_current_user)) -> Principal:
    if principal.role != "patient" or principal.patient_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient access required")
    return principal


async def require_doctor(principal: Principal = Depends(get_current_user)) -> Principal:
    await check_rate_limit("doctor_user", str(principal.user_id), 60, 60)
    if principal.role != "doctor" or principal.doctor_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Doctor access required")
    return principal


async def require_admin(principal: Principal = Depends(get_current_user)) -> Principal:
    if principal.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return principal
