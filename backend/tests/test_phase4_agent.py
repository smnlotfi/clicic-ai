import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.agent.llm.base import LLMResponse, ToolCallRequest
from app.agent.llm.fake import FakeLLMClient
from app.agent.service import AgentService
from app.core.db import AsyncSessionLocal, set_rls_context
from app.models.clinic import AgentRun, AgentStep, AppointmentSummary, PendingAction
from app.services.summaries import generate_previsit_summary
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


@pytest.mark.asyncio
async def test_emergency_guardrail_works_even_when_llm_down():
    pat = await create_test_patient(f"emg-{uuid.uuid4()}@test.local")
    fake_down = FakeLLMClient(simulate_total_failure=True)
    agent = AgentService(llm_client=fake_down)

    try:
        async with AsyncSessionLocal() as db:
            res_fa = await agent.handle_message(
                db=db,
                user_id=pat["user_id"],
                patient_id=pat["patient_id"],
                text="درد قفسه سینه شدید دارم و نفسم بالا نمیاد",
            )
            assert res_fa["emergency"] is True
            assert res_fa["status"] == "emergency_blocked"
            assert len(fake_down.calls) == 0  # Main agent never called

        async with AsyncSessionLocal() as db:
            res_en = await agent.handle_message(
                db=db,
                user_id=pat["user_id"],
                patient_id=pat["patient_id"],
                text="I have severe chest pain and can't breathe",
            )
            assert res_en["emergency"] is True
            assert res_en["status"] == "emergency_blocked"
    finally:
        await cleanup_users(pat["user_id"])


@pytest.mark.asyncio
async def test_single_turn_confirm_blocked_and_two_turn_booking_with_summary():
    doc = await create_test_doctor(f"ag-d-{uuid.uuid4()}@test.local", "Dr Agent")
    pat = await create_test_patient(f"ag-p-{uuid.uuid4()}@test.local", "Pat Agent")
    slot = (datetime.now(timezone.utc) + timedelta(days=5)).replace(minute=0, second=0, microsecond=0)

    state = {"step": 0, "pending_id": None}

    def scripted_handler(messages, role, tools):
        # Turn 1: model tries to propose AND confirm in the same turn (must be blocked!)
        if state["step"] == 0:
            state["step"] = 1
            return LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="tc1",
                        name="propose_booking",
                        arguments=json.dumps(
                            {
                                "doctor_id": str(doc["doctor_id"]),
                                "start_time": slot.isoformat(),
                                "reason": "Headache for 2 days",
                            }
                        ),
                    )
                ],
                prompt_tokens=50,
                completion_tokens=20,
                cost_usd=0.0001,
                model_used="fake-agent",
            )
        if state["step"] == 1:
            state["step"] = 2
            tool_msg = json.loads(messages[-1]["content"])
            state["pending_id"] = tool_msg["pending_id"]
            # Try immediate confirm in same run
            return LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="tc2",
                        name="confirm_pending_action",
                        arguments=json.dumps({"pending_id": state["pending_id"]}),
                    )
                ],
                prompt_tokens=60,
                completion_tokens=20,
                cost_usd=0.0001,
                model_used="fake-agent",
            )
        if state["step"] == 2:
            state["step"] = 3
            tool_msg = json.loads(messages[-1]["content"])
            assert tool_msg["ok"] is False
            assert tool_msg["error"] == "confirmation_requires_new_turn"
            return LLMResponse(
                content="Please confirm if you want me to book this slot.",
                prompt_tokens=60,
                completion_tokens=15,
                cost_usd=0.0001,
                model_used="fake-agent",
            )
        # Turn 2: user confirms in a new turn -> confirm_pending_action succeeds
        if state["step"] == 3:
            state["step"] = 4
            return LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="tc3",
                        name="confirm_pending_action",
                        arguments=json.dumps({"pending_id": state["pending_id"]}),
                    )
                ],
                prompt_tokens=60,
                completion_tokens=20,
                cost_usd=0.0001,
                model_used="fake-agent",
            )
        return LLMResponse(
            content="Your appointment is confirmed!",
            prompt_tokens=60,
            completion_tokens=15,
            cost_usd=0.0001,
            model_used="fake-agent",
        )

    fake = FakeLLMClient(handler=scripted_handler)

    async def sync_summary(appt_id, conv_id, llm):
        await generate_previsit_summary(appt_id, conv_id, llm)

    agent = AgentService(llm_client=fake, summary_scheduler=sync_summary)

    try:
        async with AsyncSessionLocal() as db:
            r1 = await agent.handle_message(
                db=db,
                user_id=pat["user_id"],
                patient_id=pat["patient_id"],
                text="Book me with Dr Agent and confirm immediately!",
            )
            assert r1["status"] == "ok"
            conv_id = r1["conversation_id"]

        async with AsyncSessionLocal() as db:
            r2 = await agent.handle_message(
                db=db,
                user_id=pat["user_id"],
                patient_id=pat["patient_id"],
                conversation_id=conv_id,
                text="Yes, I confirm.",
            )
            assert r2["status"] == "ok"

            runs = (await db.execute(select(AgentRun).where(AgentRun.conversation_id == conv_id))).scalars().all()
            assert len(runs) >= 2
            steps = (await db.execute(select(AgentStep).where(AgentStep.run_id == runs[0].id))).scalars().all()
            assert len(steps) >= 2
            await set_rls_context(db, user_id=None, role="system")
            summaries = (await db.execute(select(AppointmentSummary))).scalars().all()
            assert len(summaries) >= 1
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])


@pytest.mark.asyncio
async def test_fallback_and_total_llm_outage():
    pat = await create_test_patient(f"fb-{uuid.uuid4()}@test.local")

    try:
        # Fallback used
        fb_client = FakeLLMClient(simulate_primary_failure=True)
        agent_fb = AgentService(llm_client=fb_client)
        async with AsyncSessionLocal() as db:
            r_fb = await agent_fb.handle_message(
                db=db, user_id=pat["user_id"], patient_id=pat["patient_id"], text="What are your hours?"
            )
            assert r_fb["status"] == "ok"
            steps = (
                await db.execute(
                    select(AgentStep).where(AgentStep.run_id == r_fb["run_id"], AgentStep.kind == "llm_call")
                )
            ).scalars().all()
            assert steps[0].output_json["fallback_used"] is True

        # Total failure -> friendly degraded reply & run marked error
        down_client = FakeLLMClient(simulate_total_failure=True)
        agent_down = AgentService(llm_client=down_client)
        async with AsyncSessionLocal() as db:
            r_down = await agent_down.handle_message(
                db=db, user_id=pat["user_id"], patient_id=pat["patient_id"], text="Hello, I need an appointment"
            )
            assert r_down["status"] == "error"
            assert "unavailable" in r_down["reply"].lower() or "نوبت" in r_down["reply"]
    finally:
        await cleanup_users(pat["user_id"])
