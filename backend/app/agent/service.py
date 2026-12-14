import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import AgentContext
from app.agent.guardrails.emergency import check_emergency_guardrail, emergency_reply_message, is_persian
from app.agent.llm.base import LLMClient
from app.agent.llm.litellm_client import check_moderation_non_blocking, get_llm_client
from app.agent.loop import run_agent_loop
from app.agent.prompts import build_system_prompt
from app.agent.tracing import Tracer
from app.core.config import get_settings
from app.core.crypto import decrypt_text, encrypt_text
from app.core.db import set_rls_context
from app.core.ratelimit import check_rate_limit
from app.core.redis import get_redis
from app.models.clinic import AgentRun, Conversation, Message, PendingAction
from app.services.summaries import generate_previsit_summary

logger = logging.getLogger(__name__)

_local_conv_locks: dict[str, asyncio.Lock] = {}
_background_tasks: set[asyncio.Task] = set()

LOCK_TTL_SECONDS = 180
_RELEASE_LOCK_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
)


class ConversationBusy(Exception):
    pass


@asynccontextmanager
async def _conversation_lock(conversation_id: uuid.UUID):
    key = f"lock:conv:{conversation_id}"
    token = uuid.uuid4().hex
    redis = None
    acquired = False
    try:
        redis = get_redis()
        acquired = bool(await redis.set(key, token, nx=True, ex=LOCK_TTL_SECONDS))
    except Exception:
        logger.warning("Redis unavailable for conversation lock; using in-process lock")
        redis = None

    # Exactly one yield per path, so errors raised by the body propagate unchanged
    if redis is None:
        lock = _local_conv_locks.setdefault(key, asyncio.Lock())
        if lock.locked():
            raise ConversationBusy
        async with lock:
            yield
        return

    if not acquired:
        raise ConversationBusy
    try:
        yield
    finally:
        try:
            await redis.eval(_RELEASE_LOCK_LUA, 1, key, token)
        except Exception:
            logger.warning("Could not release conversation lock; it will expire")


async def _pending_action_lines(
    db: AsyncSession, patient_id: uuid.UUID, conversation_id: uuid.UUID
) -> list[str]:
    """Tool results are not kept in history, so re-supply open proposals on the next turn."""
    res = await db.execute(
        select(PendingAction)
        .join(AgentRun, AgentRun.id == PendingAction.created_in_run_id)
        .where(
            PendingAction.patient_id == patient_id,
            PendingAction.status == "pending",
            PendingAction.expires_at > datetime.now(timezone.utc),
            AgentRun.conversation_id == conversation_id,
        )
        .order_by(PendingAction.created_at)
    )
    lines = []
    for pa in res.scalars().all():
        details = {k: v for k, v in pa.params_json.items() if not k.startswith("reason")}
        lines.append(f"pending_id={pa.id} action={pa.action_type} details={details}")
    return lines


def _new_message(conversation_id: uuid.UUID, role: str, plaintext: str) -> Message:
    content, key_id = encrypt_text(plaintext)
    return Message(
        id=uuid.uuid4(),
        conversation_id=conversation_id,
        role=role,
        content=content or "",
        content_key_id=key_id,
        # now() in Postgres is the transaction start, which would tie user and reply
        created_at=datetime.now(timezone.utc),
    )


async def _check_daily_budget(db: AsyncSession, user_id: uuid.UUID) -> bool:
    settings = get_settings()
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    global_res = await db.execute(
        select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(AgentRun.created_at >= today_start)
    )
    if float(global_res.scalar_one()) >= settings.DAILY_COST_CAP_USD_GLOBAL:
        return False

    user_res = await db.execute(
        select(func.coalesce(func.sum(AgentRun.cost_usd), 0))
        .join(Conversation, Conversation.id == AgentRun.conversation_id)
        .where(Conversation.user_id == user_id, AgentRun.created_at >= today_start)
    )
    if float(user_res.scalar_one()) >= settings.DAILY_COST_CAP_USD_PER_USER:
        return False
    return True


class AgentService:
    """Core AI agent entry point. Has zero imports from channels/ or api/."""

    def __init__(self, llm_client: LLMClient | None = None, summary_scheduler=None) -> None:
        self.llm_client = llm_client or get_llm_client()
        self.summary_scheduler = summary_scheduler

    async def handle_message(
        self,
        *,
        db: AsyncSession,
        user_id: uuid.UUID,
        patient_id: uuid.UUID,
        text: str,
        conversation_id: uuid.UUID | None = None,
        channel: str = "web",
        on_progress=None,
        on_delta=None,
    ) -> dict:
        if len(text) > 2000:
            text = text[:2000]

        await check_rate_limit("chat_min", str(user_id), 20, 60)
        await check_rate_limit("chat_day", str(user_id), 300, 86400)
        await set_rls_context(db, user_id=user_id, role="patient")

        if conversation_id is None:
            conv = Conversation(id=uuid.uuid4(), user_id=user_id, channel=channel, status="active")
            db.add(conv)
            await db.flush()
        else:
            res = await db.execute(
                select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            )
            conv = res.scalar_one_or_none()
            if conv is None:
                conv = Conversation(id=uuid.uuid4(), user_id=user_id, channel=channel, status="active")
                db.add(conv)
                await db.flush()

        try:
            async with _conversation_lock(conv.id):
                return await self._process_locked(
                    db=db,
                    conv=conv,
                    user_id=user_id,
                    patient_id=patient_id,
                    text=text,
                    channel=channel,
                    on_progress=on_progress,
                    on_delta=on_delta,
                )
        except ConversationBusy:
            msg = (
                "در حال پردازش پیام قبلی هستم، لطفاً چند لحظه صبر کنید."
                if is_persian(text)
                else "Please wait a moment while I finish processing your previous message."
            )
            return {
                "conversation_id": conv.id,
                "run_id": uuid.uuid4(),
                "status": "busy",
                "reply": msg,
                "emergency": False,
            }

    async def _process_locked(
        self,
        *,
        db: AsyncSession,
        conv: Conversation,
        user_id: uuid.UUID,
        patient_id: uuid.UUID,
        text: str,
        channel: str,
        on_progress=None,
        on_delta=None,
    ) -> dict:
        user_msg = _new_message(conv.id, "user", text)
        db.add(user_msg)
        await db.flush()

        tracer = Tracer(db, conv.id, user_msg.id)
        ctx = AgentContext(
            user_id=user_id,
            patient_id=patient_id,
            conversation_id=conv.id,
            run_id=tracer.run_id,
            channel=channel,
            db=db,
            emergency_flagged=conv.status == "emergency_flagged",
        )

        # 1. Emergency guardrail FIRST
        if on_progress:
            await on_progress("guardrail")
        async with tracer.step("guardrail", "emergency_guardrail", {"length": len(text)}) as gst:
            guard_res = await check_emergency_guardrail(text, self.llm_client)
            gst.prompt_tokens, gst.completion_tokens = guard_res.tokens
            gst.cost_usd = guard_res.cost_usd
            gst.output_json = {"triggered": guard_res.triggered, "layer": guard_res.layer}

        if guard_res.triggered:
            conv.status = "emergency_flagged"
            reply = emergency_reply_message(text)
            db.add(_new_message(conv.id, "assistant", reply))
            await tracer.finalize(status="emergency_blocked")
            return {
                "conversation_id": conv.id,
                "run_id": tracer.run_id,
                "status": "emergency_blocked",
                "reply": reply,
                "emergency": True,
            }

        # Optional non-blocking moderation check
        await check_moderation_non_blocking(text)

        # 2. Daily budget check
        if not await _check_daily_budget(db, user_id):
            reply = (
                "سقف مصرف روزانه دستیار هوشمند تکمیل شده است. لطفاً از صفحه نوبت‌دهی دستی برای رزرو استفاده کنید."
                if is_persian(text)
                else "Daily AI assistant budget reached. Please use the manual booking page to manage your appointments."
            )
            db.add(_new_message(conv.id, "assistant", reply))
            await tracer.finalize(status="ok")
            return {
                "conversation_id": conv.id,
                "run_id": tracer.run_id,
                "status": "budget_capped",
                "reply": reply,
                "emergency": False,
            }

        # 3. Load last 20 messages
        hist_res = await db.execute(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.role.in_(["user", "assistant"]))
            .order_by(Message.created_at.desc())
            .limit(20)
        )
        history = list(reversed(hist_res.scalars().all()))

        pending = await _pending_action_lines(db, patient_id, conv.id)
        messages: list[dict] = [{"role": "system", "content": build_system_prompt(pending)}]
        for m in history:
            plain = decrypt_text(m.content, m.content_key_id) or ""
            if m.role == "user":
                messages.append({"role": "user", "content": f"<patient_message>{plain}</patient_message>"})
            else:
                messages.append({"role": "assistant", "content": plain})

        # Persist the user turn and release the transaction before slow LLM calls
        await db.commit()

        # 4. Run tool-calling loop with degraded fallback on total LLM outage (P5)
        run_status = "ok"
        run_error = None
        try:
            reply = await run_agent_loop(
                ctx=ctx,
                messages=messages,
                llm_client=self.llm_client,
                tracer=tracer,
                on_progress=on_progress,
                on_delta=on_delta,
            )
        except Exception as exc:
            logger.exception("Agent loop failed: %s", exc)
            run_status = "error"
            run_error = f"{type(exc).__name__}: {exc}"
            reply = (
                "در حال حاضر سرویس دستیار هوشمند با اختلال مواجه است. لطفاً از بخش نوبت‌دهی دستی در پنل خود استفاده کنید."
                if is_persian(text)
                else "The AI assistant is temporarily unavailable. Please use the manual booking panel to manage your appointments."
            )

        db.add(_new_message(conv.id, "assistant", reply))
        await tracer.finalize(status=run_status, error=run_error)

        for appt_id in ctx.booked_appointment_ids:
            if self.summary_scheduler is not None:
                await self.summary_scheduler(appt_id, conv.id, self.llm_client)
            else:
                task = asyncio.create_task(
                    generate_previsit_summary(appt_id, conv.id, self.llm_client)
                )
                _background_tasks.add(task)
                task.add_done_callback(_background_tasks.discard)

        return {
            "conversation_id": conv.id,
            "run_id": tracer.run_id,
            "status": run_status,
            "reply": reply,
            "emergency": False,
        }
