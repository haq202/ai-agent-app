import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, user_from_token
from app.db.models import ChatMessage, User
from app.db.session import SessionLocal, get_db
from app.rag.chat_service import run_chat

router = APIRouter(prefix="/api/chat", tags=["chat"])
MAX_QUERY_CHARS = 2000


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)


@router.post("/stream")
async def chat_sse(body: ChatRequest, request: Request, user: User = Depends(get_current_user)):
    """SSE. Lưu ý: Quick Tunnel của Cloudflare không hỗ trợ SSE; dùng WebSocket khi đi qua Quick Tunnel."""
    svc = request.app.state.services

    async def gen():
        async for event in run_chat(svc, user.id, user.role, body.query.strip()):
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
    client -> {"type":"auth","token":"<access_token>"}   (tin nhắn đầu tiên)
    server -> {"type":"ready"}
    client -> {"type":"chat","query":"..."}
    server -> {"type":"sources"|"token"|"done"|"error", ...}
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
            async for event in run_chat(svc, user_id, role, query):
                await ws.send_json(event)
    except WebSocketDisconnect:
        return
    except (HTTPException, asyncio.TimeoutError):
        await ws.close(code=4401)
    except Exception:  # noqa: BLE001
        await ws.close(code=1011)


@router.get("/history")
async def history(
    limit: int = 50, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    limit = max(1, min(limit, 200))
    rows = (
        await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.user_id == user.id)
            .order_by(ChatMessage.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        {"role": m.role, "content": m.content, "sources": m.sources, "created_at": m.created_at}
        for m in reversed(rows)
    ]


@router.delete("/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_history(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(ChatMessage).where(ChatMessage.user_id == user.id))
    await db.commit()