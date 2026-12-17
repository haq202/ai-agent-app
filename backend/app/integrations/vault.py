from cryptography.fernet import Fernet, InvalidToken

from app.core.settings import get_settings


def _fernet() -> Fernet:
    key = get_settings().token_encryption_key
    if not key:
        raise RuntimeError("Thiếu TOKEN_ENCRYPTION_KEY trong .env")
    return Fernet(key.encode())


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("Không giải mã được token (TOKEN_ENCRYPTION_KEY đã bị đổi?)") from exc

def key_is_valid() -> bool:
    try:
        _fernet()
        return True
    except (RuntimeError, ValueError):
        return False