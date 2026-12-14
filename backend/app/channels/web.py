import logging
from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import InboundMessage, OutboundMessage
from app.core.deps import Principal

logger = logging.getLogger(__name__)


class WebChannelAdapter:
    channel_name = "web"

    def verify_request(self, payload: bytes, headers: dict[str, str]) -> bool:
        return True

    def parse_inbound(self, payload: dict, headers: dict[str, str]) -> InboundMessage:
        return InboundMessage(
            channel="web",
            external_user_id=str(payload.get("user_id", "")),
            text=str(payload.get("text", "")),
            message_id=payload.get("message_id"),
            raw=payload,
        )

    async def send(self, external_user_id: str, message: OutboundMessage) -> None:
        logger.debug("WebChannelAdapter send to user=%s", external_user_id)

    async def resolve_user(self, inbound: InboundMessage, db: AsyncSession) -> Principal | None:
        return None
