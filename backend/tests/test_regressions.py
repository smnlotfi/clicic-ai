"""Regressions that only show up when the app runs as the restricted clinic_app role."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.agent.guardrails.emergency import check_keyword_layer
from app.agent.llm.base import LLMResponse, ToolCallRequest
from app.agent.llm.fake import FakeLLMClient
from app.agent.service import AgentService
from app.core.db import AsyncSessionLocal, set_rls_context
from app.core.deps import Principal
from app.models.clinic import AppointmentSummary
from app.services import appointments as appt_service
from app.services import time_blocks as tb_service
from app.services.exceptions import ConflictError, DoctorUnavailableError
from app.services.summaries import generate_previsit_summary
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


def _slot(days: int) -> datetime:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(
        hour=8, minute=0, second=0, microsecond=0
    )


@pytest.fixture
async def people():
    doc = await create_test_doctor(f"rg-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"rg-p-{uuid.uuid4()}@test.local")
    principal = Principal(
        user_id=pat["user_id"], role="patient", full_name="P", patient_id=pat["patient_id"]
    )
    yield doc, pat, principal
    await cleanup_users(doc["user_id"], pat["user_id"])


async def _as(db, person: dict, role: str = "patient") -> None:
    await set_rls_context(db, user_id=person["user_id"], role=role)


async def test_patient_cannot_book_inside_doctor_time_block(people):
    doc, pat, principal = people
    doctor = Principal(
        user_id=doc["user_id"], role="doctor", full_name="D", doctor_id=doc["doctor_id"]
    )
    async with AsyncSessionLocal() as db:
        await _as(db, doc, "doctor")
        await tb_service.create_time_block(
            db, doctor, start_time=_slot(3), end_time=_slot(3) + timedelta(hours=2)
        )
    async with AsyncSessionLocal() as db:
        await _as(db, pat)
        with pytest.raises(DoctorUnavailableError):
            await appt_service.book_appointment(
                db, principal, doctor_id=doc["doctor_id"], start_time=_slot(3)
            )


async def test_cancel_twice_is_a_domain_error(people):
    doc, pat, principal = people
    async with AsyncSessionLocal() as db:
        await _as(db, pat)
        appt = await appt_service.book_appointment(
            db, principal, doctor_id=doc["doctor_id"], start_time=_slot(4)
        )
        await appt_service.cancel_appointment(db, principal, appointment_id=appt["id"])
        with pytest.raises(ConflictError):
            await appt_service.cancel_appointment(db, principal, appointment_id=appt["id"])


def _call(name: str, args: dict) -> LLMResponse:
    return LLMResponse(
        content=None,
        tool_calls=[ToolCallRequest(id=str(uuid.uuid4()), name=name, arguments=json.dumps(args))],
    )


def _scripted(doctor_id: uuid.UUID, start: datetime, tool_results: list[dict]) -> FakeLLMClient:
    """Behaves like a real model: it learns pending_id only from the prompt it is given."""

    def handler(messages, role, tools):
        if messages[-1]["role"] == "tool":
            tool_results.append(json.loads(messages[-1]["content"]))
            return LLMResponse(content="done")
        if messages[-1]["content"].endswith("yes</patient_message>"):
            pending_id = messages[0]["content"].split("pending_id=")[1].split()[0]
            return _call("confirm_pending_action", {"pending_id": pending_id})
        return _call(
            "propose_booking",
            {"doctor_id": str(doctor_id), "start_time": start.isoformat(), "reason": "cough"},
        )

    return FakeLLMClient(handler=handler)


async def _chat(agent: AgentService, pat: dict, text: str, conversation_id=None) -> dict:
    async with AsyncSessionLocal() as db:
        return await agent.handle_message(
            db=db,
            user_id=pat["user_id"],
            patient_id=pat["patient_id"],
            text=text,
            conversation_id=conversation_id,
        )


async def test_chat_confirmation_books_and_writes_summary(people):
    doc, pat, _ = people
    results: list[dict] = []
    summaries: list[uuid.UUID] = []

    async def run_summary(appt_id, conv_id, llm):
        await generate_previsit_summary(appt_id, conv_id, llm)
        summaries.append(appt_id)

    agent = AgentService(
        llm_client=_scripted(doc["doctor_id"], _slot(5), results), summary_scheduler=run_summary
    )
    first = await _chat(agent, pat, "I have a cough, book me")
    second = await _chat(agent, pat, "yes", first["conversation_id"])

    assert second["status"] == "ok"
    assert results[-1]["status"] == "booked"
    async with AsyncSessionLocal() as db:
        await set_rls_context(db, user_id=None, role="system")
        row = await db.execute(
            select(AppointmentSummary).where(AppointmentSummary.appointment_id == summaries[0])
        )
        assert row.scalar_one_or_none() is not None


async def test_slot_lost_before_confirmation_is_reported_not_crashed(people):
    doc, pat, principal = people
    results: list[dict] = []
    agent = AgentService(llm_client=_scripted(doc["doctor_id"], _slot(6), results))
    first = await _chat(agent, pat, "book me")
    async with AsyncSessionLocal() as db:
        await _as(db, pat)
        await appt_service.book_appointment(
            db, principal, doctor_id=doc["doctor_id"], start_time=_slot(6)
        )
    second = await _chat(agent, pat, "yes", first["conversation_id"])

    assert second["status"] == "ok"
    assert results[-1]["error"] == "slot_taken"


async def test_no_booking_after_emergency_in_same_conversation(people):
    doc, pat, _ = people
    results: list[dict] = []
    agent = AgentService(llm_client=_scripted(doc["doctor_id"], _slot(7), results))
    first = await _chat(agent, pat, "I have chest pain")
    await _chat(agent, pat, "book me anyway", first["conversation_id"])

    assert results[-1]["error"] == "emergency_flagged"


@pytest.mark.parametrize(
    "text", ["I can’t breathe", "نفسم بالا نمیاد", "قفسه سینم درد می‌کنه", "می‌خوام بمیرم"]
)
def test_emergency_variants_hit_keyword_layer(text):
    assert check_keyword_layer(text) is not None


def test_keyword_inside_another_word_is_not_an_emergency():
    assert check_keyword_layer("my keystroke hurts") is None
