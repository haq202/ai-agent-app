#!/usr/bin/env python3
"""Thăm dò Gmail MCP: OAuth một lần, liệt kê công cụ, gọi thử công cụ chỉ đọc.

  export GMAIL_MCP_CLIENT_ID=...  GMAIL_MCP_CLIENT_SECRET=...
  python3 scripts/mcp_gmail_probe.py                       # liệt kê công cụ
  python3 scripts/mcp_gmail_probe.py --schemas             # kèm tham số của từng công cụ
  python3 scripts/mcp_gmail_probe.py --call search_threads --args '{"query":"newer_than:7d","pageSize":2}' --shape
  python3 scripts/mcp_gmail_probe.py --call ... --save .secrets/out.json   # lưu kết quả đầy đủ (chứa nội dung thư)

--shape chỉ in CẤU TRÚC: chuỗi được thay bằng độ dài, số/chữ được che. An toàn để dán cho người khác.
Token lưu ở .secrets/gmail_token.json (đã nằm trong .gitignore).
Script chạy được với SDK mcp v1 (mới) và v2.
"""
import argparse
import asyncio
import importlib
import json
import os
import re
import sys
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"
SCOPES = os.environ.get(
    "GMAIL_MCP_SCOPES", "https://www.googleapis.com/auth/gmail.readonly"
).split()
TOKEN_FILE = Path(".secrets/gmail_token.json")
REDIRECT_PORT = 8765

MCP_VERSION = version("mcp")
MCP_V2 = int(MCP_VERSION.split(".")[0]) >= 2


def write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    os.chmod(path, 0o600)


def pick(obj, *names, default=None):
    """Lấy thuộc tính đầu tiên tồn tại (v1 dùng camelCase, v2 dùng snake_case)."""
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def get_credentials() -> Credentials:
    client_id = os.environ.get("GMAIL_MCP_CLIENT_ID")
    client_secret = os.environ.get("GMAIL_MCP_CLIENT_SECRET")
    if not client_id or not client_secret:
        sys.exit("Thiếu GMAIL_MCP_CLIENT_ID hoặc GMAIL_MCP_CLIENT_SECRET trong môi trường")

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        if creds.valid:
            return creds
        if creds.refresh_token:
            try:
                creds.refresh(Request())
                write_private(TOKEN_FILE, creds.to_json())
                return creds
            except RefreshError:
                print("Refresh token không còn hiệu lực, cần đăng nhập lại.")

    config = {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [f"http://localhost:{REDIRECT_PORT}/"],
        }
    }
    flow = InstalledAppFlow.from_client_config(config, SCOPES)
    creds = flow.run_local_server(port=REDIRECT_PORT, access_type="offline", prompt="consent")
    write_private(TOKEN_FILE, creds.to_json())
    return creds


@asynccontextmanager
async def open_session(token: str):
    """Mở phiên MCP tới Gmail. Header xác thực phải nằm trên http client (v2) hoặc truyền trực tiếp (v1 cũ)."""
    headers = {"Authorization": f"Bearer {token}"}
    if MCP_V2:
        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client

        httpx_lib = importlib.import_module("httpx2")  # SDK v2 dùng httpx2
        async with httpx_lib.AsyncClient(
            headers=headers, timeout=httpx_lib.Timeout(30.0, read=300.0), follow_redirects=True
        ) as http_client:
            transport = streamable_http_client(MCP_URL, http_client=http_client)
            async with Client(transport) as client:
                yield client
        return

    from mcp import ClientSession

    try:
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:
        streamable_http_client = None

    if streamable_http_client is not None:
        httpx_lib = importlib.import_module("httpx")
        async with httpx_lib.AsyncClient(
            headers=headers, timeout=httpx_lib.Timeout(30.0, read=300.0), follow_redirects=True
        ) as http_client:
            async with streamable_http_client(MCP_URL, http_client=http_client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    yield session
    else:  # SDK v1 cũ chỉ có streamablehttp_client
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(MCP_URL, headers=headers) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                yield session


def shape(obj):
    """Giữ cấu trúc, bỏ nội dung: chuỗi thành độ dài, danh sách chỉ giữ phần tử đầu."""
    if isinstance(obj, dict):
        return {k: shape(v) for k, v in obj.items()}
    if isinstance(obj, list):
        if not obj:
            return []
        return [shape(obj[0]), f"... tổng {len(obj)} phần tử"]
    if isinstance(obj, str):
        return f"str({len(obj)})"
    return type(obj).__name__


def mask(text: str, limit: int = 300) -> str:
    """Che chữ và số nhưng giữ dấu câu, xuống dòng để thấy định dạng."""
    return re.sub(r"[^\W\d_]", "x", re.sub(r"\d", "9", text[:limit]))


async def run(args: argparse.Namespace) -> None:
    tool_args = json.loads(args.args)
    creds = get_credentials()
    async with open_session(creds.token) as session:
        tools = await session.list_tools()
        print(f"Kết nối thành công (mcp {MCP_VERSION}). {len(tools.tools)} công cụ:")
        for t in tools.tools:
            print(f"  - {t.name}")
            if args.schemas:
                schema = pick(t, "inputSchema", "input_schema")
                print("      " + json.dumps(schema, ensure_ascii=False, default=str))

        if not args.call:
            return
        result = await session.call_tool(args.call, tool_args)
        text = "".join(
            part for part in (getattr(c, "text", None) for c in result.content) if isinstance(part, str)
        )
        structured = pick(result, "structuredContent", "structured_content")
        print(f"\nisError={pick(result, 'isError', 'is_error')}")

        if args.save:
            write_private(
                Path(args.save),
                json.dumps({"text": text, "structured": structured}, ensure_ascii=False, indent=2, default=str),
            )
            print(f"Đã lưu kết quả đầy đủ vào {args.save} (chứa nội dung thật, không chia sẻ)")

        if args.shape:
            if structured is not None:
                print("structuredContent:", json.dumps(shape(structured), ensure_ascii=False, indent=2))
            try:
                print("text (JSON):", json.dumps(shape(json.loads(text)), ensure_ascii=False, indent=2))
            except json.JSONDecodeError:
                print(f"text không phải JSON ({len(text)} ký tự). Mẫu đã che nội dung:\n{mask(text)}")
        else:
            print(text[:500])


def explain_error(exc: BaseException, depth: int = 0) -> None:
    """In chi tiết lỗi, mở các ExceptionGroup lồng nhau do anyio tạo ra."""
    pad = "  " * depth
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            explain_error(sub, depth)
        return
    print(f"{pad}{type(exc).__name__}: {exc}")
    for attr in ("code", "message", "data", "status_code"):
        if hasattr(exc, attr):
            print(f"{pad}  {attr} = {getattr(exc, attr)!r}")
    response = getattr(exc, "response", None)
    if response is not None:
        print(f"{pad}  HTTP {getattr(response, 'status_code', '?')}: {str(getattr(response, 'text', ''))[:800]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--call", help="Tên công cụ chỉ đọc để gọi thử")
    ap.add_argument("--args", default="{}", help="Tham số JSON cho công cụ")
    ap.add_argument("--schemas", action="store_true", help="In tham số đầu vào của từng công cụ")
    ap.add_argument("--shape", action="store_true", help="In cấu trúc kết quả, đã che nội dung")
    ap.add_argument("--save", help="Lưu kết quả đầy đủ vào file (nên đặt trong .secrets/)")
    args = ap.parse_args()
    try:
        asyncio.run(run(args))
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # noqa: BLE001
        print("\nLỗi khi gọi Gmail MCP:")
        explain_error(exc)
        sys.exit(1)


if __name__ == "__main__":
    main()