import asyncio
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, user_from_token
from app.db.models import ChatMessage, Conversation, User
from app.db.session import SessionLocal, get_db
from app.rag.chat_service import run_chat

router = APIRouter(prefix="/api/chat", tags=["chat"])
MAX_QUERY_CHARS = 2000


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    conversation_id: uuid.UUID | None = None
    edit_message_id: int | None = None


class ConversationOut(BaseModel):
    id: str
    title: str
    updated_at: datetime


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _conv_out(c: Conversation) -> ConversationOut:
    return ConversationOut(id=str(c.id), title=c.title, updated_at=c.updated_at)


async def _get_owned(db: AsyncSession, conversation_id: uuid.UUID, user: User) -> Conversation:
    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy cuộc trò chuyện")
    return conv


# ---------- Streaming ----------
@router.post("/stream")
async def chat_sse(body: ChatRequest, request: Request, user: User = Depends(get_current_user)):
    """SSE. Lưu ý: Quick Tunnel của Cloudflare không hỗ trợ SSE; dùng WebSocket khi đi qua Quick Tunnel."""
    svc = request.app.state.services

    async def gen():
        async for event in run_chat(
            svc, user.id, user.role, body.query.strip(), body.conversation_id, body.edit_message_id
        ):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.websocket("/ws")
async def chat_ws(ws: WebSocket) -> None:
    """Giao thức:
    client -> {"type":"auth","token":"<access_token>"}                       (tin nhắn đầu tiên)
    server -> {"type":"ready"}
    client -> {"type":"chat","query":"...","conversation_id":"<uuid>|null"}
    server -> {"type":"conversation"|"sources"|"token"|"done"|"error", ...}
    """
    await ws.accept()
    svc = ws.app.state.services
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=10)
        if first.get("type") != "auth" or not first.get("token"):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Thiếu auth")
        async with SessionLocal() as db:
            user = await user_from_token(first["token"], db)
            user_id, role = user.id, user.role
        await ws.send_json({"type": "ready"})

        while True:
            msg = await ws.receive_json()
            query = str(msg.get("query", "")).strip()
            if msg.get("type") != "chat" or not query:
                await ws.send_json({"type": "error", "message": "Tin nhắn không hợp lệ"})
                continue
            if len(query) > MAX_QUERY_CHARS:
                await ws.send_json({"type": "error", "message": f"Tối đa {MAX_QUERY_CHARS} ký tự"})
                continue
            raw_id = msg.get("conversation_id")
            try:
                conversation_id = uuid.UUID(str(raw_id)) if raw_id else None
            except ValueError:
                await ws.send_json({"type": "error", "message": "conversation_id không hợp lệ"})
                continue
            raw_edit = msg.get("edit_message_id")
            try:
                edit_message_id = int(raw_edit) if raw_edit is not None else None
            except (TypeError, ValueError):
                await ws.send_json({"type": "error", "message": "edit_message_id không hợp lệ"})
                continue
            async for event in run_chat(svc, user_id, role, query, conversation_id, edit_message_id):
                await ws.send_json(event)
    except WebSocketDisconnect:
        return
    except (HTTPException, asyncio.TimeoutError):
        await ws.close(code=4401)
    except Exception:  # noqa: BLE001
        await ws.close(code=1011)


# ---------- Conversations ----------
@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[ConversationOut]:
    rows = (
        await db.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc())
            .limit(200)
        )
    ).all()
    return [_conv_out(c) for c in rows]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: uuid.UUID,
    body: RenameRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    conv = await _get_owned(db, conversation_id, user)
    conv.title = body.title.strip()
    await db.commit()
    return _conv_out(conv)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    conv = await _get_owned(db, conversation_id, user)
    await db.delete(conv)  # tin nhắn xóa theo nhờ ON DELETE CASCADE
    await db.commit()


@router.get("/conversations/{conversation_id}/messages")
async def conversation_messages(
    conversation_id: uuid.UUID,
    limit: int = 200,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned(db, conversation_id, user)
    limit = max(1, min(limit, 500))
    rows = (
        await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "sources": m.sources,
            "created_at": m.created_at,
        }
        for m in reversed(rows)
    ]