import logging
import uuid
from pathlib import Path

import asyncio

from app.db.models import Document
from app.db.session import SessionLocal
from app.ingest.chunking import split_text
from app.ingest.parsers import parse_file
from app.services import Services

logger = logging.getLogger(__name__)


async def ingest_document(svc: Services, doc_id: uuid.UUID) -> None:
    async with SessionLocal() as db:
        doc = await db.get(Document, doc_id)
        if doc is None:
            return
        try:
            segments = await asyncio.to_thread(parse_file, Path(doc.storage_path))
            chunks: list[dict] = []
            for seg in segments:
                for text in split_text(seg.text, svc.domain.chunk_size, svc.domain.chunk_overlap):
                    chunks.append({"text": text, "location": seg.location, "chunk_index": len(chunks)})
            if not chunks:
                raise ValueError("Không tạo được chunk nào từ tài liệu")

            vectors = await svc.embedder.aembed([c["text"] for c in chunks])
            await svc.store.upsert_chunks(
                doc_id=str(doc.id),
                filename=doc.filename,
                allowed_roles=list(doc.allowed_roles),
                chunks=chunks,
                vectors=vectors,
            )
            doc.status = "ready"
            doc.chunk_count = len(chunks)
            doc.error = None
            logger.info("Ingested %s: %d chunks", doc.filename, len(chunks))
        except Exception as exc:  # noqa: BLE001 - lưu lỗi cho người dùng xem
            logger.exception("Ingest failed for %s", doc.filename)
            doc.status = "failed"
            doc.error = str(exc)[:500]
            try:
                await svc.store.delete_document(str(doc.id))
            except Exception:  # noqa: BLE001
                logger.warning("Cleanup of partial vectors failed for %s", doc.id)
        await db.commit()