import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.service import AgentService
from app.core.crypto import decrypt_text
from app.core.db import get_db
from app.core.deps import Principal, require_patient
from app.core.security import verify_csrf
from app.models.clinic import Conversation, Message
from app.schemas.chat import ChatMessageRequest, ChatMessageResponse, StoredMessageOut

router = APIRouter(prefix="/chat", tags=["chat"])


def get_agent_service() -> AgentService:
    return AgentService()


@router.post(
    "/messages",
    response_model=ChatMessageResponse,
    dependencies=[Depends(verify_csrf)],
)
async def send_chat_message(
    body: ChatMessageRequest,
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
):
    assert principal.patient_id is not None
    res = await agent_service.handle_message(
        db=db,
        user_id=principal.user_id,
        patient_id=principal.patient_id,
        text=body.text,
        conversation_id=body.conversation_id,
        channel="web",
    )
    return ChatMessageResponse(**res)


@router.post("/messages/stream", dependencies=[Depends(verify_csrf)])
async def stream_chat_message(
    body: ChatMessageRequest,
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
    agent_service: AgentService = Depends(get_agent_service),
):
    assert principal.patient_id is not None
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def on_progress(stage: str) -> None:
        await queue.put(f"event: progress\ndata: {json.dumps({'stage': stage})}\n\n")

    async def on_delta(text: str) -> None:
        await queue.put(f"event: delta\ndata: {json.dumps({'text': text}, ensure_ascii=False)}\n\n")

    async def _run() -> None:
        try:
            res = await agent_service.handle_message(
                db=db,
                user_id=principal.user_id,
                patient_id=principal.patient_id,
                text=body.text,
                conversation_id=body.conversation_id,
                channel="web",
                on_progress=on_progress,
                on_delta=on_delta,
            )
            payload = ChatMessageResponse(**res).model_dump_json()
            await queue.put(f"event: final\ndata: {payload}\n\n")
        finally:
            await queue.put(None)

    task = asyncio.create_task(_run())

    async def event_gen():
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/conversations/{conversation_id}/messages", response_model=list[StoredMessageOut])
async def get_conversation_messages(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_patient),
    db: AsyncSession = Depends(get_db),
):
    conv_res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == principal.user_id,
        )
    )
    if conv_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msg_res = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.role.in_(["user", "assistant"]))
        .order_by(Message.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    return [
        StoredMessageOut(
            id=m.id,
            role=m.role,
            content=decrypt_text(m.content, m.content_key_id) or "",
            created_at=m.created_at,
        )
        for m in msg_res.scalars().all()
    ]
