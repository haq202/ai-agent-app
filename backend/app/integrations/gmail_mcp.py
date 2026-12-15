import json
from contextlib import asynccontextmanager
from typing import Any

import httpx2  # SDK mcp v2 dùng httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"
# Chỉ cho phép công cụ đọc. Mọi công cụ khác (gửi, xóa, gắn nhãn...) bị chặn ở đây.
ALLOWED_TOOLS = frozenset({"search_threads", "get_thread"})


class GmailToolError(Exception):
    pass


def _pick(obj: Any, *names: str) -> Any:
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


@asynccontextmanager
async def open_session(access_token: str):
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=httpx2.Timeout(30.0, read=300.0),
        follow_redirects=True,
    ) as http_client:
        transport = streamable_http_client(MCP_URL, http_client=http_client)
        async with Client(transport) as client:
            yield client


async def call_tool(session: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name not in ALLOWED_TOOLS:
        raise GmailToolError(f"Công cụ không được phép: {name}")
    result = await session.call_tool(name, arguments)
    text = "".join(
        part for part in (getattr(c, "text", None) for c in result.content) if isinstance(part, str)
    )
    if _pick(result, "isError", "is_error"):
        raise GmailToolError(text[:300] or "Công cụ báo lỗi")
    structured = _pick(result, "structuredContent", "structured_content")
    if isinstance(structured, dict):
        return structured
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GmailToolError("Kết quả công cụ không phải JSON") from exc
    if not isinstance(data, dict):
        raise GmailToolError("Kết quả công cụ không phải đối tượng JSON")
    return data


def extract_messages(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Lấy danh sách thư từ kết quả get_thread (chấp nhận hai dạng cấu trúc)."""
    if isinstance(data.get("messages"), list):
        return data["messages"]
    thread = data.get("thread")
    if isinstance(thread, dict) and isinstance(thread.get("messages"), list):
        return thread["messages"]
    raise GmailToolError(f"Không nhận dạng được cấu trúc get_thread (các khóa: {sorted(data)[:10]})")