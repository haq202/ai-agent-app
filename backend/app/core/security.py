from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.settings import Settings

_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_token(
    sub: str, token_type: str, expires: timedelta, settings: Settings, ver: int = 0
) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": sub, "type": token_type, "ver": ver, "iat": now, "exp": now + expires}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, settings: Settings, expected_type: str) -> tuple[str, int]:
    """Trả về (user id, token_version). Ném ValueError nếu token sai/hết hạn/sai loại."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise ValueError("Invalid or expired token") from exc
    if payload.get("type") != expected_type or not payload.get("sub"):
        raise ValueError("Wrong token type")
    return str(payload["sub"]), int(payload.get("ver", 0))