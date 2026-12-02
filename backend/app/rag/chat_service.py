import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select

from app.db.models import ChatMessage
from app.db.session import SessionLocal
from app.services import Services

logger = logging.getLogger(__name__)


async def load_history(user_id: uuid.UUID, limit: int) -> list[dict[str, str]]:
    if limit <= 0:
        return []
    async with SessionLocal() as db:
        rows = (
            await db.scalars(
                select(ChatMessage)
                .where(ChatMessage.user_id == user_id)
                .order_by(ChatMessage.id.desc())
                .limit(limit)
            )
        ).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


async def run_chat(
    svc: Services, user_id: uuid.UUID, role: str, query: str
) -> AsyncIterator[dict[str, Any]]:
    history = await load_history(user_id, svc.domain.history_messages)
    async with SessionLocal() as db:
        db.add(ChatMessage(user_id=user_id, role="user", content=query))
        await db.commit()

    state = {"query": query, "user_role": role, "history": history}
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    try:
        async for event in svc.rag.graph.astream(state, stream_mode="custom"):
            if event.get("type") == "token":
                parts.append(event["content"])
            elif event.get("type") == "sources":
                sources = event["sources"]
            yield event
    except Exception:  # noqa: BLE001
        logger.exception("Chat pipeline failed")
        yield {
            "type": "error",
            "message": "Không thể xử lý yêu cầu (kiểm tra LLM server, Qdrant hoặc embedding).",
        }
        return

    async with SessionLocal() as db:
        db.add(
            ChatMessage(
                user_id=user_id, role="assistant", content="".join(parts), sources=sources or None
            )
        )
        await db.commit()