import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.agent.context import AgentContext
from app.core.crypto import decrypt_text, encrypt_text
from app.models.clinic import PendingAction
from app.services import appointments as appt_service
from app.services import availability as avail_service
from app.services import clinic_info as clinic_info_service
from app.services import doctors as doctor_service
from app.services.exceptions import DomainError

logger = logging.getLogger(__name__)

READ_ONLY_TOOLS = frozenset(
    {"get_clinic_info", "list_doctors", "find_available_slots", "list_my_appointments"}
)

# Strict OpenAI function schemas (no identity parameters exposed to the model)
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_clinic_info",
            "description": "Get clinic hours, location, cancellation policy, or contact info.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "enum": ["hours", "location", "cancellation_policy", "contact", "all"],
                    }
                },
                "required": ["topic"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_doctors",
            "description": "List clinic doctors, optionally filtered by medical specialty.",
            "parameters": {
                "type": "object",
                "properties": {
                    "specialty": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_available_slots",
            "description": "Find available appointment time slots for a doctor within a date range (max 10 slots returned).",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string", "description": "Doctor UUID"},
                    "date_from": {"type": "string", "description": "Start date YYYY-MM-DD"},
                    "date_to": {"type": "string", "description": "End date YYYY-MM-DD"},
                },
                "required": ["doctor_id", "date_from", "date_to"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_appointments",
            "description": "List the current patient's appointments.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_booking",
            "description": "Propose a new appointment booking and create a pending confirmation for the patient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {"type": "string"},
                    "start_time": {"type": "string", "description": "ISO-8601 datetime"},
                    "reason": {"type": "string"},
                },
                "required": ["doctor_id", "start_time"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_reschedule",
            "description": "Propose rescheduling an existing appointment and create a pending confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "appointment_id": {"type": "string"},
                    "new_start_time": {"type": "string", "description": "ISO-8601 datetime"},
                },
                "required": ["appointment_id", "new_start_time"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_cancellation",
            "description": "Propose cancelling an existing appointment and create a pending confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "appointment_id": {"type": "string"},
                },
                "required": ["appointment_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_pending_action",
            "description": "Execute a previously proposed pending action ONLY after the patient explicitly confirms in a new message.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pending_id": {"type": "string"},
                },
                "required": ["pending_id"],
                "additionalProperties": False,
            },
        },
    },
]


class _ClinicInfoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Literal["hours", "location", "cancellation_policy", "contact", "all"] = "all"


class _ListDoctorsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    specialty: str | None = Field(default=None, max_length=100)


class _FindSlotsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_id: uuid.UUID
    date_from: date
    date_to: date


class _EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ProposeBookingArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doctor_id: uuid.UUID
    start_time: datetime
    reason: str | None = Field(default=None, max_length=500)


class _ProposeRescheduleArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointment_id: uuid.UUID
    new_start_time: datetime


class _ProposeCancelArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointment_id: uuid.UUID


class _ConfirmPendingArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pending_id: uuid.UUID


async def _execute_pending(pa: PendingAction, ctx: AgentContext, principal) -> dict[str, Any]:
    params = pa.params_json
    if pa.action_type == "book":
        booked = await appt_service.book_appointment(
            ctx.db,
            principal,
            doctor_id=uuid.UUID(params["doctor_id"]),
            start_time=datetime.fromisoformat(params["start_time"]),
            reason=decrypt_text(params.get("reason_enc"), params.get("reason_key_id")),
            created_via=ctx.channel,
        )
        ctx.booked_appointment_ids.append(booked["id"])
        return {"ok": True, "appointment_id": str(booked["id"]), "status": "booked"}

    if pa.action_type == "reschedule":
        updated = await appt_service.reschedule_appointment(
            ctx.db,
            principal,
            appointment_id=uuid.UUID(params["appointment_id"]),
            new_start_time=datetime.fromisoformat(params["new_start_time"]),
        )
        return {"ok": True, "appointment_id": str(updated["id"]), "status": "rescheduled"}

    cancelled = await appt_service.cancel_appointment(
        ctx.db, principal, appointment_id=uuid.UUID(params["appointment_id"])
    )
    return {"ok": True, "appointment_id": str(cancelled["id"]), "status": "cancelled"}


async def execute_tool(name: str, raw_args: str, ctx: AgentContext) -> dict[str, Any]:
    from app.core.deps import Principal

    principal = Principal(
        user_id=ctx.user_id,
        role="patient",
        full_name="Patient",
        patient_id=ctx.patient_id,
    )

    try:
        parsed_raw = json.loads(raw_args) if raw_args else {}
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid_json", "message": "Invalid JSON arguments"}

    # A conversation that raised an emergency must not end in a routine booking
    if ctx.emergency_flagged and name in ("propose_booking", "propose_reschedule", "confirm_pending_action"):
        return {
            "ok": False,
            "error": "emergency_flagged",
            "message": "Booking is disabled in this conversation. Direct the patient to emergency services.",
        }

    try:
        if name == "get_clinic_info":
            args = _ClinicInfoArgs(**parsed_raw)
            info = await clinic_info_service.get_clinic_info(ctx.db, args.topic)
            return {"ok": True, "info": info}

        if name == "list_doctors":
            args = _ListDoctorsArgs(**parsed_raw)
            docs = await doctor_service.list_doctors(ctx.db, specialty=args.specialty)
            return {"ok": True, "doctors": docs}

        if name == "find_available_slots":
            args = _FindSlotsArgs(**parsed_raw)
            slots = await avail_service.get_available_slots(
                ctx.db, args.doctor_id, args.date_from, args.date_to, max_slots=10
            )
            return {
                "ok": True,
                "slots": [
                    {"start_time": s.isoformat(), "end_time": e.isoformat()}
                    for s, e in slots
                ],
            }

        if name == "list_my_appointments":
            _EmptyArgs(**parsed_raw)
            appts = await appt_service.list_for_patient(ctx.db, principal, limit=20)
            return {
                "ok": True,
                "appointments": [
                    {
                        "id": str(a["id"]),
                        "doctor_name": a["doctor_name"],
                        "start_time": a["start_time"].isoformat(),
                        "end_time": a["end_time"].isoformat(),
                        "status": a["status"],
                    }
                    for a in appts
                ],
            }

        if name == "propose_booking":
            args = _ProposeBookingArgs(**parsed_raw)
            doc = await doctor_service.get_doctor_by_id(ctx.db, args.doctor_id)
            if doc is None:
                return {"ok": False, "error": "not_found", "message": "Doctor not found"}
            start_utc = appt_service._normalize_utc(args.start_time)
            await appt_service.validate_new_slot(ctx.db, doc, start_utc)
            enc_reason, reason_key_id = encrypt_text(args.reason)

            pending_id = uuid.uuid4()
            ctx.db.add(
                PendingAction(
                    id=pending_id,
                    patient_id=ctx.patient_id,
                    action_type="book",
                    params_json={
                        "doctor_id": str(args.doctor_id),
                        "start_time": start_utc.isoformat(),
                        "reason_enc": enc_reason,
                        "reason_key_id": reason_key_id,
                    },
                    created_in_run_id=ctx.run_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                    status="pending",
                )
            )
            await ctx.db.flush()
            return {
                "ok": True,
                "pending_id": str(pending_id),
                "summary": f"Book appointment with {doc.user.full_name} at {start_utc.isoformat()}",
                "instruction": "Ask the patient to confirm before calling confirm_pending_action.",
            }

        if name == "propose_reschedule":
            args = _ProposeRescheduleArgs(**parsed_raw)
            new_utc = appt_service._normalize_utc(args.new_start_time)
            appt, _ = await appt_service.get_own_active_appointment(
                ctx.db, principal, args.appointment_id
            )
            doc = await doctor_service.get_doctor_by_id(ctx.db, appt.doctor_id)
            await appt_service.validate_new_slot(ctx.db, doc, new_utc)
            pending_id = uuid.uuid4()
            ctx.db.add(
                PendingAction(
                    id=pending_id,
                    patient_id=ctx.patient_id,
                    action_type="reschedule",
                    params_json={
                        "appointment_id": str(args.appointment_id),
                        "new_start_time": new_utc.isoformat(),
                    },
                    created_in_run_id=ctx.run_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                    status="pending",
                )
            )
            await ctx.db.flush()
            return {
                "ok": True,
                "pending_id": str(pending_id),
                "summary": f"Reschedule appointment {args.appointment_id} to {new_utc.isoformat()}",
                "instruction": "Ask the patient to confirm before calling confirm_pending_action.",
            }

        if name == "propose_cancellation":
            args = _ProposeCancelArgs(**parsed_raw)
            _, start = await appt_service.get_own_active_appointment(
                ctx.db, principal, args.appointment_id
            )
            pending_id = uuid.uuid4()
            ctx.db.add(
                PendingAction(
                    id=pending_id,
                    patient_id=ctx.patient_id,
                    action_type="cancel",
                    params_json={"appointment_id": str(args.appointment_id)},
                    created_in_run_id=ctx.run_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                    status="pending",
                )
            )
            await ctx.db.flush()
            return {
                "ok": True,
                "pending_id": str(pending_id),
                "summary": f"Cancel appointment on {start.isoformat()}",
                "instruction": "Ask the patient to confirm before calling confirm_pending_action.",
            }

        if name == "confirm_pending_action":
            args = _ConfirmPendingArgs(**parsed_raw)
            res = await ctx.db.execute(
                select(PendingAction).where(
                    PendingAction.id == args.pending_id,
                    PendingAction.patient_id == ctx.patient_id,
                ).with_for_update()
            )
            pa = res.scalar_one_or_none()
            if pa is None:
                return {"ok": False, "error": "not_found", "message": "Pending action not found"}
            if pa.status != "pending":
                return {"ok": False, "error": "already_used", "message": "Pending action is no longer pending"}
            if pa.expires_at < datetime.now(timezone.utc):
                pa.status = "expired"
                return {"ok": False, "error": "expired", "message": "Pending action has expired"}
            # Server-enforced two-turn security rule (S6)
            if pa.created_in_run_id == ctx.run_id:
                return {
                    "ok": False,
                    "error": "confirmation_requires_new_turn",
                    "message": "Patient must confirm in a separate message before execution.",
                }

            # Consume first: the service commits, so status and booking are saved atomically
            pa.status = "confirmed"
            try:
                return await _execute_pending(pa, ctx, principal)
            except DomainError:
                pa.status = "cancelled"
                raise

        return {"ok": False, "error": "unknown_tool", "message": f"Unknown tool: {name}"}

    except ValidationError as exc:
        return {"ok": False, "error": "validation_error", "message": str(exc)}
    except DomainError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
    except Exception as exc:
        logger.exception("Unexpected error in tool %s: %s", name, exc)
        return {"ok": False, "error": "internal_error", "message": "An unexpected error occurred"}
