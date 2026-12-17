import asyncio
import logging
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete, func, select

from app.core.domain import DomainConfig
from app.core.roles import ROLE_ADMIN
from app.core.settings import Settings
from app.db.models import Document, EmailThread, OAuthCredential, utcnow
from app.db.session import SessionLocal
from app.ingest.chunking import split_text
from app.ingest.embeddings import Embedder
from app.integrations.gmail_auth import ReauthRequired, refresh_access_token, revoke_token
from app.integrations.gmail_mcp import call_tool, extract_messages, open_session
from app.integrations.vault import decrypt, key_is_valid
from app.rag.vectorstore import VectorStore

logger = logging.getLogger(__name__)

MAX_ROUNDS = 60  # số lượt tối đa trong một lần chạy (mỗi lượt xử lý tối đa max_threads_per_run thread)


@dataclass(frozen=True)
class SyncConfig:
    query: str = "in:inbox -category:promotions -category:social -in:spam newer_than:90d"
    auto_sync: bool = True
    auto_continue: bool = True
    interval_minutes: int = 60
    max_threads_listed: int = 1000
    max_threads_per_run: int = 100
    max_messages_per_thread: int = 30
    max_chars_per_message: int = 6000
    fetch_concurrency: int = 3
    allowed_roles: tuple[str, ...] = (ROLE_ADMIN,)


def load_sync_config(path: str) -> SyncConfig:
    p = Path(path)
    if not p.exists():
        return SyncConfig()
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    d = SyncConfig()
    return SyncConfig(
        query=str(raw.get("query", d.query)),
        auto_sync=bool(raw.get("auto_sync", d.auto_sync)),
        auto_continue=bool(raw.get("auto_continue", d.auto_continue)),
        interval_minutes=max(5, int(raw.get("interval_minutes", d.interval_minutes))),
        max_threads_listed=int(raw.get("max_threads_listed", d.max_threads_listed)),
        max_threads_per_run=int(raw.get("max_threads_per_run", d.max_threads_per_run)),
        max_messages_per_thread=int(raw.get("max_messages_per_thread", d.max_messages_per_thread)),
        max_chars_per_message=int(raw.get("max_chars_per_message", d.max_chars_per_message)),
        fetch_concurrency=max(1, min(8, int(raw.get("fetch_concurrency", d.fetch_concurrency)))),
        allowed_roles=tuple(raw.get("allowed_roles", d.allowed_roles)),
    )


@dataclass
class SyncProgress:
    running: bool = False
    phase: str = ""
    total: int = 0
    done: int = 0
    failed: int = 0
    remaining: int = 0
    first_error: str | None = field(default=None)


_QUOTED_LINE = re.compile(r"^\s*>.*$", re.MULTILINE)


def clean_body(text: str, limit: int) -> str:
    text = text.replace("\r\n", "\n")
    text = _QUOTED_LINE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit]


def thread_stats(thread: dict[str, Any]) -> tuple[int, int]:
    messages = thread.get("messages") or []
    count = int(thread.get("messageCount") or len(messages) or 0)
    last = 0
    for m in messages:
        try:
            last = max(last, int(m.get("internalDate") or 0))
        except (TypeError, ValueError):
            pass
    return count, last


def message_ms(m: dict[str, Any]) -> int | None:
    """Thời điểm của một thư (mili giây UTC): ưu tiên internalDate, không có thì đọc trường date (ISO)."""
    try:
        if m.get("internalDate"):
            return int(m["internalDate"])
    except (TypeError, ValueError):
        pass
    try:
        return int(datetime.fromisoformat(str(m.get("date") or "").replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def build_chunks(
    messages: list[dict[str, Any]], cfg: SyncConfig, chunk_size: int, overlap: int
) -> tuple[list[dict[str, Any]], str]:
    chunks: list[dict[str, Any]] = []
    subject = ""
    for m in messages[-cfg.max_messages_per_thread :]:
        msg_subject = str(m.get("subject") or "").strip()
        subject = subject or msg_subject
        sender = str(m.get("sender") or "").strip()
        date = str(m.get("date") or "").strip()
        to = ", ".join(str(x) for x in (m.get("toRecipients") or []))
        body = clean_body(str(m.get("plaintextBody") or m.get("snippet") or ""), cfg.max_chars_per_message)
        if not body:
            continue
        text = f"Từ: {sender}\nĐến: {to}\nNgày: {date}\nChủ đề: {msg_subject}\n\n{body}"
        location = " · ".join(p for p in (date, sender) if p)
        date_ms = message_ms(m)
        for i, part in enumerate(split_text(text, chunk_size, overlap)):
            if i > 0 and msg_subject:
                part = f"Chủ đề: {msg_subject}\n{part}"
            chunks.append(
                {"text": part, "location": location, "chunk_index": len(chunks), "date_ms": date_ms}
            )
    return chunks, subject


class GmailSyncService:
    def __init__(self, settings: Settings, domain: DomainConfig, embedder: Embedder, store: VectorStore) -> None:
        self.settings = settings
        self.domain = domain
        self.embedder = embedder
        self.store = store
        self.cfg = load_sync_config(settings.gmail_sync_config_path)
        self.lock = asyncio.Lock()
        self.progress = SyncProgress()
        self._access: tuple[str, float] | None = None
        self._task: asyncio.Task | None = None

    # ---------- trạng thái ----------
    async def _credential(self) -> OAuthCredential | None:
        async with SessionLocal() as db:
            return await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))

    async def is_connected(self) -> bool:
        cred = await self._credential()
        return cred is not None and not cred.needs_reauth

    def reset_token_cache(self) -> None:
        self._access = None

    async def status(self) -> dict[str, Any]:
        async with SessionLocal() as db:
            cred = await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))
            count = await db.scalar(select(func.count()).select_from(EmailThread))
        s = self.settings
        return {
            "configured": bool(s.gmail_mcp_client_id and s.gmail_mcp_client_secret and key_is_valid()),
            "connected": cred is not None,
            "needs_reauth": bool(cred and cred.needs_reauth),
            "last_sync_at": cred.last_sync_at.isoformat() if cred and cred.last_sync_at else None,
            "last_sync_status": cred.last_sync_status if cred else None,
            "last_sync_error": cred.last_sync_error if cred else None,
            "thread_count": count or 0,
            "sync": asdict(self.progress),
            "query": self.cfg.query,
        }

    # ---------- chạy đồng bộ ----------
    def start_background(self, full: bool = False) -> bool:
        if self.progress.running or self.lock.locked():
            return False
        self.progress = SyncProgress(running=True, phase="Đang khởi động")
        self._task = asyncio.create_task(self.run(full=full))
        return True

    async def scheduler_loop(self) -> None:
        await asyncio.sleep(30)
        while True:
            try:
                if self.cfg.auto_sync and await self.is_connected() and not self.lock.locked():
                    await self.run()
            except Exception:  # noqa: BLE001
                logger.exception("Lỗi trong vòng đồng bộ định kỳ")
            await asyncio.sleep(self.cfg.interval_minutes * 60)

    async def run(self, full: bool = False) -> None:
        """full=True: xóa toàn bộ thư đã đồng bộ rồi tải lại từ đầu (dùng khi đổi cách lưu dữ liệu)."""
        async with self.lock:
            self.progress = SyncProgress(running=True, phase="Đang kết nối Gmail")
            status, error, reauth = "ok", None, False
            try:
                if full:
                    self.progress.phase = "Đang xóa dữ liệu cũ"
                    await self._wipe_threads()
                rounds = 0
                while True:
                    rounds += 1
                    self.progress.done = 0
                    failed_before = self.progress.failed
                    await self._sync()
                    ok_in_round = self.progress.done - (self.progress.failed - failed_before)
                    if (
                        not self.cfg.auto_continue
                        or self.progress.remaining <= 0
                        or ok_in_round <= 0
                        or rounds >= MAX_ROUNDS
                    ):
                        break
                if self.progress.failed:
                    status, error = "partial", self.progress.first_error
            except ReauthRequired:
                status, error, reauth = "error", "Cần kết nối lại Gmail (quyền đã hết hạn hoặc bị thu hồi)", True
            except Exception as exc:  # noqa: BLE001
                logger.exception("Đồng bộ Gmail thất bại")
                status, error = "error", f"{type(exc).__name__}: {str(exc)[:300]}"
            finally:
                await self._save_result(status, error, reauth)
                self.progress.running = False
                self.progress.phase = "Hoàn tất" if status != "error" else "Lỗi"

    async def _save_result(self, status: str, error: str | None, reauth: bool) -> None:
        async with SessionLocal() as db:
            cred = await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))
            if cred is None:
                return
            cred.last_sync_at = utcnow()
            cred.last_sync_status = status
            cred.last_sync_error = error
            if reauth:
                cred.needs_reauth = True
            cred.updated_at = utcnow()
            await db.commit()

    async def _access_token(self, refresh_token: str) -> str:
        if self._access and self._access[1] > time.time():
            return self._access[0]
        token, expiry = await refresh_access_token(self.settings, refresh_token)
        self._access = (token, expiry)
        return token

    def _record_failure(self, exc: BaseException) -> None:
        self.progress.failed += 1
        if self.progress.first_error is None:
            self.progress.first_error = f"{type(exc).__name__}: {str(exc)[:200]}"
        logger.warning("Lỗi đồng bộ một thread: %s", type(exc).__name__)

    async def _sync(self) -> None:
        cred = await self._credential()
        if cred is None:
            raise RuntimeError("Chưa kết nối Gmail")
        admin_id = cred.connected_by
        access = await self._access_token(decrypt(cred.refresh_token_enc))

        async with open_session(access) as session:
            # 1) Liệt kê thread khớp truy vấn
            self.progress.phase = "Đang liệt kê thư"
            candidates: list[dict[str, Any]] = []
            page_token: str | None = None
            while len(candidates) < self.cfg.max_threads_listed:
                args: dict[str, Any] = {"query": self.cfg.query, "pageSize": 50, "view": "THREAD_VIEW_SUMMARY"}
                if page_token:
                    args["pageToken"] = page_token
                data = await call_tool(session, "search_threads", args)
                for t in data.get("threads") or []:
                    if not t.get("id"):
                        continue
                    count, last_ms = thread_stats(t)
                    candidates.append({"id": str(t["id"]), "count": count, "last_ms": last_ms, "view_url": t.get("viewUrl")})
                page_token = data.get("nextPageToken")
                if not page_token:
                    break

            # 2) Chỉ giữ thread mới hoặc có thay đổi
            async with SessionLocal() as db:
                rows = (
                    await db.scalars(
                        select(EmailThread).where(EmailThread.thread_id.in_([c["id"] for c in candidates]))
                    )
                ).all() if candidates else []
            known = {r.thread_id: (r.message_count, r.last_internal_ms) for r in rows}
            changed = [c for c in candidates if known.get(c["id"]) != (c["count"], c["last_ms"])]
            batch = changed[: self.cfg.max_threads_per_run]
            self.progress.total = len(batch)
            self.progress.remaining = len(changed) - len(batch)
            self.progress.phase = "Đang xử lý thư"

            await self._process(session, batch, admin_id)

    async def _process(self, session: Any, batch: list[dict[str, Any]], admin_id: uuid.UUID) -> None:
        """Tải thread song song, embed gộp theo nhóm rồi lưu lần lượt."""
        semaphore = asyncio.Semaphore(self.cfg.fetch_concurrency)

        async def fetch(cand: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                return await call_tool(
                    session, "get_thread", {"threadId": cand["id"], "messageFormat": "PLAIN_TEXT"}
                )

        group_size = max(1, self.cfg.fetch_concurrency * 2)
        for start in range(0, len(batch), group_size):
            group = batch[start : start + group_size]
            t0 = time.perf_counter()
            results = await asyncio.gather(*(fetch(c) for c in group), return_exceptions=True)
            fetch_s = time.perf_counter() - t0

            prepared: list[tuple[dict[str, Any], list[dict[str, Any]], str, str | None]] = []
            for cand, res in zip(group, results):
                if isinstance(res, ReauthRequired):
                    raise res
                if isinstance(res, BaseException):
                    self._record_failure(res)
                    self.progress.done += 1
                    continue
                try:
                    chunks, title, view_url = self._prepare(cand, res)
                except Exception as exc:  # noqa: BLE001
                    self._record_failure(exc)
                    self.progress.done += 1
                    continue
                if chunks:
                    prepared.append((cand, chunks, title, view_url))
                else:
                    self.progress.done += 1
            if not prepared:
                continue

            t1 = time.perf_counter()
            texts = [c["text"] for _, chunks, _, _ in prepared for c in chunks]
            vectors = await self.embedder.aembed(texts)
            embed_s = time.perf_counter() - t1

            t2 = time.perf_counter()
            offset = 0
            for cand, chunks, title, view_url in prepared:
                vecs = vectors[offset : offset + len(chunks)]
                offset += len(chunks)
                try:
                    await self._store(cand, admin_id, chunks, vecs, title, view_url)
                except Exception as exc:  # noqa: BLE001
                    self._record_failure(exc)
                self.progress.done += 1
            logger.info(
                "Gmail sync: nhóm %d thread | tải %.1fs | embed %.1fs (%d chunk) | lưu %.1fs",
                len(group), fetch_s, embed_s, len(texts), time.perf_counter() - t2,
            )

    def _prepare(
        self, cand: dict[str, Any], data: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], str, str | None]:
        messages = extract_messages(data)
        chunks, subject = build_chunks(messages, self.cfg, self.domain.chunk_size, self.domain.chunk_overlap)
        view_url = cand.get("view_url") or next((m.get("viewUrl") for m in messages if m.get("viewUrl")), None)
        return chunks, (subject or "(không có chủ đề)")[:500], view_url

    async def _store(
        self,
        cand: dict[str, Any],
        admin_id: uuid.UUID,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]],
        title: str,
        view_url: str | None,
    ) -> None:
        thread_id = cand["id"]
        roles = sorted(set(self.cfg.allowed_roles) | {ROLE_ADMIN})
        extra: dict[str, Any] = {"source": "gmail"}
        if view_url:
            extra["url"] = view_url

        async with SessionLocal() as db:
            row = await db.get(EmailThread, thread_id)
            doc = await db.get(Document, row.document_id) if row else None
            if doc is None:
                if row is not None:
                    await db.delete(row)
                    await db.flush()
                doc = Document(
                    id=uuid.uuid4(),
                    filename=title,
                    content_type="message/rfc822",
                    size_bytes=0,
                    status="processing",
                    allowed_roles=roles,
                    storage_path=f"gmail:{thread_id}",
                    uploaded_by=admin_id,
                )
                db.add(doc)
                await db.flush()
                row = EmailThread(thread_id=thread_id, document_id=doc.id)
                db.add(row)
            else:
                await self.store.delete_document(str(doc.id))  # thay thế vector cũ
                doc.filename = title
                doc.allowed_roles = roles
            await self.store.upsert_chunks(
                doc_id=str(doc.id),
                filename=title,
                allowed_roles=roles,
                chunks=chunks,
                vectors=vectors,
                extra=extra,
            )
            doc.status = "ready"
            doc.error = None
            doc.chunk_count = len(chunks)
            doc.size_bytes = sum(len(c["text"]) for c in chunks)
            row.message_count = cand["count"]
            row.last_internal_ms = cand["last_ms"]
            row.updated_at = utcnow()
            await db.commit()

    # ---------- xóa dữ liệu và ngắt kết nối ----------
    async def _wipe_threads(self) -> None:
        """Xóa toàn bộ thư đã đồng bộ (vector và bản ghi), giữ nguyên kết nối Gmail."""
        async with SessionLocal() as db:
            doc_ids = (await db.scalars(select(EmailThread.document_id))).all()
        for doc_id in doc_ids:
            await self.store.delete_document(str(doc_id))
        async with SessionLocal() as db:
            await db.execute(delete(Document).where(Document.storage_path.like("gmail:%")))
            await db.commit()

    async def disconnect(self) -> None:
        async with SessionLocal() as db:
            cred = await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))
            if cred is None:
                return
            enc = cred.refresh_token_enc
        await self._wipe_threads()
        async with SessionLocal() as db:
            await db.execute(delete(OAuthCredential).where(OAuthCredential.provider == "gmail"))
            await db.commit()
        self.reset_token_cache()
        try:
            await revoke_token(decrypt(enc))
        except RuntimeError:
            logger.warning("Không giải mã được token để thu hồi tại Google; hãy thu hồi thủ công ở trang quản lý tài khoản")
        self.progress = SyncProgress()