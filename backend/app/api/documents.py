import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.roles import ALL_ROLES, ROLE_ADMIN, ROLE_EDITOR
from app.db.models import Document, User
from app.db.session import get_db
from app.ingest.parsers import SUPPORTED_EXTENSIONS
from app.ingest.pipeline import ingest_document

router = APIRouter(prefix="/api/documents", tags=["documents"])


class DocumentOut(BaseModel):
    id: str
    filename: str
    size_bytes: int
    status: str
    error: str | None
    chunk_count: int
    allowed_roles: list[str]
    uploaded_by: str
    created_at: datetime


def doc_out(d: Document) -> DocumentOut:
    return DocumentOut(
        id=str(d.id),
        filename=d.filename,
        size_bytes=d.size_bytes,
        status=d.status,
        error=d.error,
        chunk_count=d.chunk_count,
        allowed_roles=list(d.allowed_roles),
        uploaded_by=str(d.uploaded_by),
        created_at=d.created_at,
    )


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[DocumentOut]:
    stmt = (
        select(Document)
        .where(~Document.storage_path.like("gmail:%"))
        .order_by(Document.created_at.desc())
    )
    if user.role != ROLE_ADMIN:
        stmt = stmt.where(Document.allowed_roles.any(user.role))
    return [doc_out(d) for d in (await db.scalars(stmt)).all()]


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    allowed_roles: str = Form("admin,editor,viewer"),
    user: User = Depends(require_roles(ROLE_ADMIN, ROLE_EDITOR)),
    db: AsyncSession = Depends(get_db),
) -> DocumentOut:
    svc = request.app.state.services
    filename = Path(file.filename or "").name
    ext = Path(filename).suffix.lower()
    if not filename or ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Định dạng không hỗ trợ. Hỗ trợ: {sorted(SUPPORTED_EXTENSIONS)}",
        )

    roles = {r.strip() for r in allowed_roles.split(",") if r.strip()}
    if not roles <= set(ALL_ROLES):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"allowed_roles phải thuộc {ALL_ROLES}")
    roles.add(ROLE_ADMIN)  # admin luôn đọc được mọi tài liệu

    doc_id = uuid.uuid4()
    upload_dir = Path(svc.settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{doc_id}{ext}"

    limit = svc.settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"File vượt quá {svc.settings.max_upload_mb}MB",
                    )
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise

    doc = Document(
        id=doc_id,
        filename=filename,
        content_type=file.content_type or "",
        size_bytes=size,
        status="processing",
        allowed_roles=sorted(roles),
        storage_path=str(dest),
        uploaded_by=user.id,
    )
    db.add(doc)
    await db.commit()
    background.add_task(ingest_document, svc, doc_id)
    return doc_out(doc)


@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> DocumentOut:
    doc = await db.get(Document, doc_id)
    if doc is None or (user.role != ROLE_ADMIN and user.role not in doc.allowed_roles):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy tài liệu")
    return doc_out(doc)


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_roles(ROLE_ADMIN, ROLE_EDITOR)),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = request.app.state.services
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy tài liệu")
    if user.role != ROLE_ADMIN and doc.uploaded_by != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ admin hoặc người tải lên mới được xóa")
    await svc.store.delete_document(str(doc.id))
    Path(doc.storage_path).unlink(missing_ok=True)
    await db.delete(doc)
    await db.commit()