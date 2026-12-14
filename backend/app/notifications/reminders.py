import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import AsyncSessionLocal, set_rls_context
from app.models.clinic import Notification
from app.notifications.base import NotificationProvider
from app.notifications.logging_provider import LoggingNotificationProvider

logger = logging.getLogger(__name__)


async def run_reminder_cycle(
    db: AsyncSession,
    provider: NotificationProvider | None = None,
) -> int:
    provider = provider or LoggingNotificationProvider()
    await set_rls_context(db, user_id=None, role="system")

    now = datetime.now(timezone.utc)
    win_start = now + timedelta(hours=23)
    win_end = now + timedelta(hours=24)

    # Idempotent selection using FOR UPDATE SKIP LOCKED + immediate update
    res = await db.execute(
        text(
            """
            WITH picked AS (
                SELECT a.id, a.patient_id, lower(a.during) AS appt_start
                FROM appointments a
                WHERE a.status = 'booked'
                  AND a.reminder_sent_at IS NULL
                  AND lower(a.during) >= :win_start
                  AND lower(a.during) <= :win_end
                ORDER BY lower(a.during) ASC
                FOR UPDATE OF a SKIP LOCKED
                LIMIT 50
            )
            UPDATE appointments a
            SET reminder_sent_at = :now
            FROM picked
            WHERE a.id = picked.id
            RETURNING a.id, a.patient_id, picked.appt_start
            """
        ),
        {"win_start": win_start, "win_end": win_end, "now": now},
    )
    rows = res.all()
    for appt_id, pat_id, appt_start in rows:
        result = await provider.send(
            recipient=str(pat_id),
            subject="Appointment Reminder",
            body=f"Reminder: you have a clinic appointment at {appt_start.isoformat()}.",
        )
        db.add(
            Notification(
                id=uuid.uuid4(),
                appointment_id=appt_id,
                channel=provider.name,
                kind="appointment_reminder_24h",
                status="sent" if result.ok else "failed",
            )
        )
    await db.commit()
    return len(rows)


async def reminder_worker_loop(stop_event: asyncio.Event) -> None:
    interval = max(10, get_settings().REMINDER_INTERVAL_SECONDS)
    provider = LoggingNotificationProvider()
    while not stop_event.is_set():
        try:
            async with AsyncSessionLocal() as db:
                sent = await run_reminder_cycle(db, provider)
                if sent:
                    logger.info("Sent %d appointment reminders", sent)
        except Exception as exc:
            logger.exception("Reminder worker error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue
