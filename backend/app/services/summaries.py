import logging
import time
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.core.crypto import decrypt_text, encrypt_text
from app.core.db import AsyncSessionLocal, set_rls_context
from app.models.clinic import AgentRun, AgentStep, AppointmentSummary, Message

logger = logging.getLogger(__name__)

SUMMARY_SYSTEM_PROMPT = (
    "You are a clinical intake assistant preparing a concise pre-visit summary for a doctor.\n"
    "Rules:\n"
    "- Summarize ONLY what the patient explicitly stated in the conversation.\n"
    "- Do NOT diagnose, speculate, or add medical facts the patient did not say.\n"
    "- Structure cleanly with: Reason for visit, Reported symptoms (patient's words, duration/severity if mentioned), "
    "Questions or notes, and Anything unclear.\n"
    "- Keep it concise and objective."
)


async def generate_previsit_summary(
    appointment_id: uuid.UUID,
    conversation_id: uuid.UUID,
    llm_client=None,
) -> None:
    if llm_client is None:
        from app.agent.llm.litellm_client import get_llm_client
        llm_client = get_llm_client()

    async with AsyncSessionLocal() as db:
        await set_rls_context(db, user_id=None, role="system")
        existing = await db.execute(
            select(AppointmentSummary.id).where(AppointmentSummary.appointment_id == appointment_id)
        )
        if existing.scalar_one_or_none() is not None:
            return

        msg_res = await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role.in_(["user", "assistant"]),
            )
            .order_by(Message.created_at.asc())
        )
        msgs = msg_res.scalars().all()
        if not msgs:
            return

        transcript_lines = []
        for m in msgs[-20:]:
            plain = decrypt_text(m.content, m.content_key_id) or ""
            transcript_lines.append(f"{m.role}: {plain}")
        transcript = "\n".join(transcript_lines)

        run = AgentRun(
            id=uuid.uuid4(),
            conversation_id=conversation_id,
            status="ok",
        )
        db.add(run)
        await db.flush()

        start = time.perf_counter()
        try:
            resp = await llm_client.complete(
                messages=[
                    {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                    {"role": "user", "content": f"<conversation_transcript>\n{transcript}\n</conversation_transcript>"},
                ],
                role="summary",
                temperature=0.1,
                max_tokens=400,
            )
            latency_ms = int((time.perf_counter() - start) * 1000)
            enc_summary, key_id = encrypt_text(resp.content or "No summary generated.")
            db.add(
                AppointmentSummary(
                    id=uuid.uuid4(),
                    appointment_id=appointment_id,
                    summary_text=enc_summary or "",
                    summary_key_id=key_id,
                    model=resp.model_used,
                )
            )
            db.add(
                AgentStep(
                    id=uuid.uuid4(),
                    run_id=run.id,
                    step_index=0,
                    kind="llm_call",
                    name="previsit_summary",
                    output_json={"model": resp.model_used, "fallback_used": resp.fallback_used},
                    latency_ms=latency_ms,
                    prompt_tokens=resp.prompt_tokens,
                    completion_tokens=resp.completion_tokens,
                    cost_usd=Decimal(str(resp.cost_usd)),
                )
            )
            run.latency_ms = latency_ms
            run.prompt_tokens = resp.prompt_tokens
            run.completion_tokens = resp.completion_tokens
            run.cost_usd = Decimal(str(resp.cost_usd))
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.exception("Failed to generate pre-visit summary for appointment %s: %s", appointment_id, exc)
