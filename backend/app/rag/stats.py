from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from app.db.models import Document, EmailThread, OAuthCredential
from app.db.session import SessionLocal
from app.rag.textutil import format_dt, format_ms


async def corpus_stats(role: str) -> dict[str, Any]:
    """Thống kê trong phạm vi tài liệu mà role này được xem."""
    visible = Document.allowed_roles.any(role)
    is_mail = Document.storage_path.like("gmail:%")
    async with SessionLocal() as db:
        mail_threads = await db.scalar(
            select(func.count()).select_from(Document).where(visible, is_mail, Document.status == "ready")
        )
        files = await db.scalar(
            select(func.count()).select_from(Document).where(visible, ~is_mail, Document.status == "ready")
        )
        row = (
            await db.execute(
                select(
                    func.min(EmailThread.last_internal_ms),
                    func.max(EmailThread.last_internal_ms),
                    func.coalesce(func.sum(EmailThread.message_count), 0),
                )
                .join(Document, Document.id == EmailThread.document_id)
                .where(visible, EmailThread.last_internal_ms > 0)
            )
        ).one()
        last_sync: datetime | None = None
        if role == "admin":
            cred = await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))
            last_sync = cred.last_sync_at if cred else None
    return {
        "mail_threads": int(mail_threads or 0),
        "files": int(files or 0),
        "oldest_ms": row[0],
        "newest_ms": row[1],
        "mail_messages": int(row[2] or 0),
        "last_sync": last_sync,
    }


def format_stats(stats: dict[str, Any], lang: str, tz: str) -> str:
    mails, files = stats["mail_threads"], stats["files"]
    parts: list[str] = []
    if lang == "vi":
        if mails:
            parts.append(
                f"Dạ, trong phạm vi bạn được xem, hiện đã đồng bộ {mails} luồng thư (tổng khoảng {stats['mail_messages']} thư)."
            )
            if stats["oldest_ms"] and stats["newest_ms"]:
                parts.append(
                    f"Thư cũ nhất vào {format_ms(stats['oldest_ms'], tz, lang)}, thư mới nhất vào {format_ms(stats['newest_ms'], tz, lang)}."
                )
            if stats.get("last_sync"):
                parts.append(f"Lần đồng bộ gần nhất: {format_dt(stats['last_sync'], tz, lang)}.")
        else:
            parts.append("Dạ, trong phạm vi bạn được xem, hiện chưa có thư nào được đồng bộ.")
        if files:
            parts.append(f"Ngoài ra có {files} tệp tài liệu đã tải lên.")
    else:
        if mails:
            parts.append(
                f"Within what you can access, {mails} email threads are synced (about {stats['mail_messages']} messages)."
            )
            if stats["oldest_ms"] and stats["newest_ms"]:
                parts.append(
                    f"The oldest is from {format_ms(stats['oldest_ms'], tz, lang)} and the newest from {format_ms(stats['newest_ms'], tz, lang)}."
                )
            if stats.get("last_sync"):
                parts.append(f"Last sync: {format_dt(stats['last_sync'], tz, lang)}.")
        else:
            parts.append("Within what you can access, no emails have been synced yet.")
        if files:
            parts.append(f"There are also {files} uploaded document files.")
    return " ".join(parts)