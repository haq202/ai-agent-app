import time
import urllib.parse

import httpx

from app.core.settings import Settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class ReauthRequired(Exception):
    """Refresh token không còn hiệu lực, admin cần kết nối lại."""

class OAuthExchangeError(Exception):
    """Lỗi khi đổi mã xác thực lấy token. `code` là mã lỗi của Google (hoặc "network")."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _creds(settings: Settings) -> tuple[str, str]:
    if not settings.gmail_mcp_client_id or not settings.gmail_mcp_client_secret:
        raise RuntimeError("Thiếu GMAIL_MCP_CLIENT_ID hoặc GMAIL_MCP_CLIENT_SECRET trong .env")
    return settings.gmail_mcp_client_id, settings.gmail_mcp_client_secret


def _google_error(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        return str(data.get("error_description") or data.get("error") or resp.status_code)
    except ValueError:
        return str(resp.status_code)


def build_auth_url(settings: Settings, state: str) -> str:
    client_id, _ = _creds(settings)
    params = {
        "client_id": client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


async def exchange_code(settings: Settings, code: str) -> dict:
    client_id, client_secret = _creds(settings)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
    except httpx.HTTPError as exc:
        raise OAuthExchangeError("network", type(exc).__name__) from exc
    if resp.status_code != 200:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        raise OAuthExchangeError(
            str(data.get("error") or resp.status_code), str(data.get("error_description") or "")
        )
    return resp.json()


async def refresh_access_token(settings: Settings, refresh_token: str) -> tuple[str, float]:
    """Trả về (access_token, thời điểm hết hạn theo time.time())."""
    client_id, client_secret = _creds(settings)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
            },
        )
    if resp.status_code == 400 and "invalid_grant" in resp.text:
        raise ReauthRequired("Refresh token không còn hiệu lực")
    if resp.status_code != 200:
        raise RuntimeError(f"Không làm mới được access token: {_google_error(resp)}")
    data = resp.json()
    return data["access_token"], time.time() + int(data.get("expires_in", 3600)) - 60


async def revoke_token(token: str) -> None:
    """Thu hồi quyền tại Google (cố gắng hết sức, bỏ qua lỗi)."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(REVOKE_URL, data={"token": token})
    except httpx.HTTPError:
        pass