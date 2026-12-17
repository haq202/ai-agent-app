import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatMessage, Conversation, utcnow
from app.db.session import SessionLocal
from app.services import Services

logger = logging.getLogger(__name__)


def make_title(query: str, max_len: int = 60) -> str:
    one_line = " ".join(query.split())
    return one_line if len(one_line) <= max_len else one_line[: max_len - 1] + "…"


async def load_history(
    db: AsyncSession, conversation_id: uuid.UUID, limit: int
) -> list[dict[str, str]]:
    if limit <= 0:
        return []
    rows = (
        await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id.desc())
            .limit(limit)
        )
    ).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


async def run_chat(
    svc: Services,
    user_id: uuid.UUID,
    role: str,
    query: str,
    conversation_id: uuid.UUID | None = None,
    edit_message_id: int | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """edit_message_id: sửa một câu hỏi cũ. Câu đó và mọi tin phía sau bị xóa rồi hỏi lại."""
    new_conversation: dict[str, Any] | None = None
    async with SessionLocal() as db:
        if conversation_id is None:
            if edit_message_id is not None:
                yield {"type": "error", "message": "Không thể sửa tin nhắn khi chưa có cuộc trò chuyện"}
                return
            conv = Conversation(user_id=user_id, title=make_title(query))
            db.add(conv)
            await db.commit()
            conversation_id = conv.id
            new_conversation = {"type": "conversation", "id": str(conv.id), "title": conv.title}
            history: list[dict[str, str]] = []
        else:
            existing = await db.get(Conversation, conversation_id)
            if existing is None or existing.user_id != user_id:
                yield {"type": "error", "message": "Không tìm thấy cuộc trò chuyện"}
                return
            if edit_message_id is not None:
                target = await db.get(ChatMessage, edit_message_id)
                if (
                    target is None
                    or target.conversation_id != conversation_id
                    or target.user_id != user_id
                    or target.role != "user"
                ):
                    yield {"type": "error", "message": "Không tìm thấy câu hỏi cần sửa"}
                    return
                await db.execute(
                    delete(ChatMessage).where(
                        ChatMessage.conversation_id == conversation_id,
                        ChatMessage.id >= edit_message_id,
                    )
                )
                await db.commit()
            history = await load_history(db, conversation_id, svc.domain.history_messages)
        user_msg = ChatMessage(
            conversation_id=conversation_id, user_id=user_id, role="user", content=query
        )
        db.add(user_msg)
        await db.commit()
        user_message_id = user_msg.id

    if new_conversation:
        yield new_conversation
    yield {"type": "user_saved", "id": user_message_id}

    state = {"query": query, "user_role": role, "history": history}
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    try:
        async for event in svc.rag.graph.astream(state, stream_mode="custom"):
            if event.get("type") == "token":
                parts.append(event["content"])
            elif event.get("type") == "sources":
                sources = event["sources"]
            elif event.get("type") == "answer_fix":
                parts = [event["content"]]  # lưu bản đã dọn (xóa dòng lặp, [n] không có thật)
            yield event
    except Exception:  # noqa: BLE001
        logger.exception("Chat pipeline failed")
        yield {
            "type": "error",
            "message": "Dạ, tôi chưa xử lý được yêu cầu này. Bạn vui lòng kiểm tra LLM server, Qdrant rồi thử lại ạ.",
        }
        return

    async with SessionLocal() as db:
        assistant_msg = ChatMessage(
            conversation_id=conversation_id,
            user_id=user_id,
            role="assistant",
            content="".join(parts),
            sources=sources or None,
        )
        db.add(assistant_msg)
        conv = await db.get(Conversation, conversation_id)
        if conv is not None:
            conv.updated_at = utcnow()
        await db.commit()
        assistant_message_id = assistant_msg.id
    yield {"type": "assistant_saved", "id": assistant_message_id}