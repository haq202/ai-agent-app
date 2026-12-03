from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, user_from_token
from app.core.ratelimit import FailureLimiter
from app.core.security import create_token, hash_password, verify_password
from app.core.settings import get_settings
from app.db.models import User
from app.db.session import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])

REFRESH_COOKIE = "refresh_token"
REFRESH_PATH = "/api/auth"
_login_limiter = FailureLimiter(max_failures=5, window_seconds=900)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool


def user_out(u: User) -> UserOut:
    return UserOut(id=str(u.id), email=u.email, full_name=u.full_name, role=u.role, is_active=u.is_active)


def _access_token(user: User) -> AccessToken:
    s = get_settings()
    token = create_token(
        str(user.id), "access", timedelta(minutes=s.access_token_minutes), s, user.token_version
    )
    return AccessToken(access_token=token)


def _set_refresh_cookie(request: Request, response: Response, user: User) -> None:
    s = get_settings()
    token = create_token(
        str(user.id), "refresh", timedelta(days=s.refresh_token_days), s, user.token_version
    )
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        max_age=s.refresh_token_days * 86400,
        httponly=True,
        secure=request.url.scheme == "https",  # tự bật khi đi qua HTTPS (tunnel)
        samesite="lax",
        path=REFRESH_PATH,
    )


@router.post("/login", response_model=AccessToken)
async def login(
    body: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> AccessToken:
    client = request.client.host if request.client else "unknown"
    key = f"{client}:{body.email.lower()}"
    if _login_limiter.is_blocked(key):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Đăng nhập sai quá nhiều lần. Thử lại sau {_login_limiter.retry_after(key)} giây.",
        )
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        _login_limiter.record_failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sai email hoặc mật khẩu")
    _login_limiter.reset(key)
    _set_refresh_cookie(request, response, user)
    return _access_token(user)


@router.post("/refresh", response_model=AccessToken)
async def refresh(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> AccessToken:
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Chưa đăng nhập")
    user = await user_from_token(token, db, expected_type="refresh")
    _set_refresh_cookie(request, response, user)
    return _access_token(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout() -> Response:
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    return resp


@router.post("/change-password", response_model=AccessToken)
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AccessToken:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mật khẩu hiện tại không đúng")
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mật khẩu mới phải khác mật khẩu hiện tại")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # vô hiệu hóa mọi phiên khác
    await db.commit()
    _set_refresh_cookie(request, response, user)  # phiên hiện tại vẫn tiếp tục
    return _access_token(user)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return user_out(user)