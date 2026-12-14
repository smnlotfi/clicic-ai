from typing import Protocol
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Principal


class InboundMessage(BaseModel):
    channel: str
    external_user_id: str
    text: str
    message_id: str | None = None
    raw: dict | None = None


class OutboundMessage(BaseModel):
    text: str
    quick_replies: list[str] = Field(default_factory=list)


class ChannelAdapter(Protocol):
    channel_name: str

    def verify_request(self, payload: bytes, headers: dict[str, str]) -> bool: ...

    def parse_inbound(self, payload: dict, headers: dict[str, str]) -> InboundMessage: ...

    async def send(self, external_user_id: str, message: OutboundMessage) -> None: ...

    async def resolve_user(self, inbound: InboundMessage, db: AsyncSession) -> Principal | None: ...
