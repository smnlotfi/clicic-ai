import uuid
from dataclasses import dataclass, field
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class AgentContext:
    user_id: uuid.UUID
    patient_id: uuid.UUID
    conversation_id: uuid.UUID
    run_id: uuid.UUID
    channel: str
    db: AsyncSession
    emergency_flagged: bool = False
    booked_appointment_ids: list[uuid.UUID] = field(default_factory=list)
