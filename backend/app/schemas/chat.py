import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: uuid.UUID | None = None
    text: str = Field(min_length=1, max_length=2000)


class ChatMessageResponse(BaseModel):
    conversation_id: uuid.UUID
    run_id: uuid.UUID
    status: str
    reply: str
    emergency: bool = False


class StoredMessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
