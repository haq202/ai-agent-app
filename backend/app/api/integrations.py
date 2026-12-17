import re
import logging
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.roles import ROLE_ADMIN
from app.core.security import create_token, decode_token
from app.core.settings import get_settings
from app.db.models import OAuthCredential, User, utcnow
from app.db.session import get_db
from app.integrations.gmail_auth import SCOPE, OAuthExchangeError, build_auth_url, exchange_code
from app.integrations.vault import encrypt

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations/gmail", tags=["integrations"])
admin_only = require_roles(ROLE_ADMIN)


def _back(result: str, reason: str = "") -> RedirectResponse:
    suffix = f"&reason={reason}" if reason else ""
    return RedirectResponse(f"/?view=integrations&gmail={result}{suffix}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/status")
async def gmail_status(request: Request, _: User = Depends(admin_only)):
    return await request.app.state.gmail_sync.status()


@router.post("/connect")
async def gmail_connect(user: User = Depends(admin_only)):
    s = get_settings()
    state = create_token(str(user.id), "gmail_state", timedelta(minutes=10), s, user.token_version)
    try:
        return {"authorization_url": build_auth_url(s, state)}
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc


@router.get("/callback")
async def gmail_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Google chuyển hướng trình duyệt về đây. Danh tính admin lấy từ `state` đã ký."""
    if error:
        return _back("error", "denied")
    if not code or not state:
        return _back("error", "state")
    s = get_settings()
    try:
        sub, version = decode_token(state, s, "gmail_state")
        user = await db.get(User, uuid.UUID(sub))
    except ValueError:
        return _back("error", "state")
    if user is None or not user.is_active or user.role != ROLE_ADMIN or user.token_version != version:
        return _back("error", "state")

    try:
        tokens = await exchange_code(s, code)
    except OAuthExchangeError as exc:
        logger.warning("Đổi mã OAuth Gmail thất bại: %s", exc)
        reason = "network" if exc.code == "network" else "g_" + re.sub(r"[^a-z_]", "", exc.code.lower())
        return _back("error", reason)

    refresh = tokens.get("refresh_token")
    scope = str(tokens.get("scope", ""))
    if not refresh:
        return _back("error", "token")
    if SCOPE not in scope.split():
        return _back("error", "scope")
    try:
        encrypted = encrypt(refresh)
    except Exception:  # noqa: BLE001
        logger.exception("Mã hóa token thất bại (kiểm tra TOKEN_ENCRYPTION_KEY)")
        return _back("error", "key")

    cred = await db.scalar(select(OAuthCredential).where(OAuthCredential.provider == "gmail"))
    if cred is None:
        db.add(OAuthCredential(provider="gmail", refresh_token_enc=encrypted, scope=scope, connected_by=user.id))
    else:
        cred.refresh_token_enc = encrypted
        cred.scope = scope
        cred.connected_by = user.id
        cred.needs_reauth = False
        cred.updated_at = utcnow()
    await db.commit()
    request.app.state.gmail_sync.reset_token_cache()
    return _back("connected")


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def gmail_sync_now(request: Request, _: User = Depends(admin_only)):
    svc = request.app.state.gmail_sync
    if not await svc.is_connected():
        raise HTTPException(status.HTTP_409_CONFLICT, "Chưa kết nối Gmail hoặc cần kết nối lại")
    if not svc.start_background():
        raise HTTPException(status.HTTP_409_CONFLICT, "Đang đồng bộ")
    return {"started": True}

@router.post("/resync", status_code=status.HTTP_202_ACCEPTED)
async def gmail_resync(request: Request, _: User = Depends(admin_only)):
    """Xóa thư đã đồng bộ và tải lại từ đầu (giữ nguyên kết nối Gmail)."""
    svc = request.app.state.gmail_sync
    if not await svc.is_connected():
        raise HTTPException(status.HTTP_409_CONFLICT, "Chưa kết nối Gmail hoặc cần kết nối lại")
    if not svc.start_background(full=True):
        raise HTTPException(status.HTTP_409_CONFLICT, "Đang đồng bộ")
    return {"started": True}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def gmail_disconnect(request: Request, _: User = Depends(admin_only)) -> None:
    svc = request.app.state.gmail_sync
    if svc.progress.running:
        raise HTTPException(status.HTTP_409_CONFLICT, "Đang đồng bộ, hãy thử lại sau")
    await svc.disconnect()