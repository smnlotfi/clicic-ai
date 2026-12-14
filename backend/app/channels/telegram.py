import hmac
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import InboundMessage, OutboundMessage
from app.core.config import get_settings
from app.core.deps import Principal
from app.models.clinic import ChannelIdentity, Patient, User

logger = logging.getLogger(__name__)


class TelegramAdapter:
    channel_name = "telegram"

    def verify_request(self, payload: bytes, headers: dict[str, str]) -> bool:
        secret = get_settings().TELEGRAM_WEBHOOK_SECRET
        header_val = ""
        for k, v in headers.items():
            if k.lower() == "x-telegram-bot-api-secret-token":
                header_val = v
                break
        if not secret or not header_val:
            return False
        return hmac.compare_digest(secret, header_val)

    def parse_inbound(self, payload: dict, headers: dict[str, str]) -> InboundMessage:
        msg = payload.get("message") or {}
        sender = msg.get("from") or msg.get("chat") or {}
        return InboundMessage(
            channel="telegram",
            external_user_id=str(sender.get("id", "")),
            text=str(msg.get("text", "")),
            message_id=str(msg["message_id"]) if msg.get("message_id") is not None else None,
            raw=payload,
        )

    async def send(self, external_user_id: str, message: OutboundMessage) -> None:
        # Skeleton: log instead of making live Telegram Bot API network calls
        logger.info("TelegramAdapter outbound to external_id=%s (len=%d)", external_user_id, len(message.text))

    async def resolve_user(self, inbound: InboundMessage, db: AsyncSession) -> Principal | None:
        res = await db.execute(
            select(ChannelIdentity).where(
                ChannelIdentity.channel == "telegram",
                ChannelIdentity.external_id == inbound.external_user_id,
            )
        )
        ci = res.scalar_one_or_none()
        if ci is None:
            return None

        user_res = await db.execute(select(User).where(User.id == ci.user_id))
        user = user_res.scalar_one_or_none()
        if user is None or user.role != "patient":
            return None

        pat_id = (await db.execute(select(Patient.id).where(Patient.user_id == user.id))).scalar_one_or_none()
        if pat_id is None:
            return None
        return Principal(user_id=user.id, role="patient", full_name=user.full_name, patient_id=pat_id)
