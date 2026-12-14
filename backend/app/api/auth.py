import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import Principal, get_current_user
from app.core.ratelimit import (
    clear_failed_logins,
    is_email_locked,
    rate_limit_ip,
    record_failed_login,
)
from app.core.security import (
    clear_auth_cookies,
    create_access_token,
    dummy_verify_password,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    set_auth_cookies,
    validate_password_strength,
    verify_csrf,
    verify_origin,
    verify_password,
)
from app.models.clinic import Doctor, Patient, RefreshToken, User
from app.schemas.auth import AuthMessageResponse, LoginRequest, RegisterRequest, UserResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=AuthMessageResponse,
    dependencies=[Depends(rate_limit_ip("auth_register", 5, 60))],
)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    verify_origin(request)
    validate_password_strength(body.password)

    email = body.email.strip().lower()
    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        # Generic error to avoid email enumeration (S3)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to complete registration with the provided details",
        )

    user_id = uuid.uuid4()
    patient_id = uuid.uuid4()
    user = User(
        id=user_id,
        email=email,
        password_hash=hash_password(body.password),
        role="patient",
        full_name=body.full_name.strip(),
    )
    patient = Patient(id=patient_id, user_id=user_id, phone=body.phone)
    db.add(user)
    await db.flush()
    db.add(patient)

    settings = get_settings()
    raw_refresh = generate_refresh_token()
    family_id = uuid.uuid4()
    db.add(
        RefreshToken(
            id=uuid.uuid4(),
            user_id=user_id,
            family_id=family_id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=request.headers.get("user-agent", "")[:500],
        )
    )
    await record_audit(
        db,
        actor_user_id=user_id,
        action="register",
        resource_type="user",
        resource_id=str(user_id),
        request=request,
    )
    await db.commit()

    access = create_access_token(user_id, "patient")
    set_auth_cookies(response, access_token=access, refresh_token=raw_refresh)
    return AuthMessageResponse(
        message="Registered",
        user=UserResponse(
            user_id=user_id,
            role="patient",
            full_name=user.full_name,
            patient_id=patient_id,
        ),
    )


@router.post(
    "/login",
    response_model=AuthMessageResponse,
    dependencies=[Depends(rate_limit_ip("auth_login", 5, 60))],
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    verify_origin(request)
    email = body.email.strip().lower()

    if await is_email_locked(email):
        dummy_verify_password(body.password)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()

    if user is None:
        dummy_verify_password(body.password)
        await record_failed_login(email)
        await record_audit(
            db,
            actor_user_id=None,
            action="login_failed",
            resource_type="user",
            request=request,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if not verify_password(body.password, user.password_hash):
        await record_failed_login(email)
        await record_audit(
            db,
            actor_user_id=user.id,
            action="login_failed",
            resource_type="user",
            resource_id=str(user.id),
            request=request,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    await clear_failed_logins(email)

    patient_id = None
    doctor_id = None
    if user.role == "patient":
        patient_id = (await db.execute(select(Patient.id).where(Patient.user_id == user.id))).scalar_one_or_none()
    elif user.role == "doctor":
        doctor_id = (await db.execute(select(Doctor.id).where(Doctor.user_id == user.id))).scalar_one_or_none()

    settings = get_settings()
    raw_refresh = generate_refresh_token()
    family_id = uuid.uuid4()
    db.add(
        RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            family_id=family_id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=request.headers.get("user-agent", "")[:500],
        )
    )
    await record_audit(
        db,
        actor_user_id=user.id,
        action="login_success",
        resource_type="user",
        resource_id=str(user.id),
        request=request,
    )
    await db.commit()

    access = create_access_token(user.id, user.role)
    set_auth_cookies(response, access_token=access, refresh_token=raw_refresh)
    return AuthMessageResponse(
        message="Logged in",
        user=UserResponse(
            user_id=user.id,
            role=user.role,
            full_name=user.full_name,
            patient_id=patient_id,
            doctor_id=doctor_id,
        ),
    )


@router.post("/refresh", response_model=AuthMessageResponse, dependencies=[Depends(verify_csrf)])
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    raw_refresh = request.cookies.get("refresh_token")
    if not raw_refresh:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token")

    token_hash = hash_refresh_token(raw_refresh)
    res = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    rt = res.scalar_one_or_none()
    if rt is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    now = datetime.now(timezone.utc)

    # Reuse / theft detection (S1)
    if rt.used_at is not None or rt.revoked_at is not None:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == rt.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await record_audit(
            db,
            actor_user_id=rt.user_id,
            action="refresh_family_revoked",
            resource_type="refresh_token_family",
            resource_id=str(rt.family_id),
            request=request,
        )
        await db.commit()
        clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token reuse detected")

    if rt.expires_at < now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired")

    user_res = await db.execute(select(User).where(User.id == rt.user_id))
    user = user_res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    # Rotate token
    rt.used_at = now
    settings = get_settings()
    new_raw = generate_refresh_token()
    db.add(
        RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            family_id=rt.family_id,
            token_hash=hash_refresh_token(new_raw),
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            user_agent=request.headers.get("user-agent", "")[:500],
        )
    )
    await db.commit()

    access = create_access_token(user.id, user.role)
    set_auth_cookies(response, access_token=access, refresh_token=new_raw)
    return AuthMessageResponse(message="Refreshed")


@router.post("/logout", response_model=AuthMessageResponse, dependencies=[Depends(verify_csrf)])
async def logout(
    request: Request,
    response: Response,
    principal: Principal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == principal.user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await record_audit(
        db,
        actor_user_id=principal.user_id,
        action="logout",
        resource_type="user",
        resource_id=str(principal.user_id),
        request=request,
    )
    await db.commit()
    clear_auth_cookies(response)
    return AuthMessageResponse(message="Logged out")


@router.get("/me", response_model=UserResponse)
async def me(principal: Principal = Depends(get_current_user)):
    return UserResponse(
        user_id=principal.user_id,
        role=principal.role,
        full_name=principal.full_name,
        patient_id=principal.patient_id,
        doctor_id=principal.doctor_id,
    )
