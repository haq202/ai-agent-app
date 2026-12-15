#!/usr/bin/env python3
"""Chẩn đoán Gmail MCP bằng HTTP thô (không qua SDK). Không in token, không in nội dung thư.

  python3 scripts/mcp_gmail_raw.py
"""
import json
import urllib.error
import urllib.parse
import urllib.request

from mcp_gmail_probe import MCP_URL, get_credentials, shape  # cùng thư mục scripts/

PROTOCOL_VERSION = "2025-06-18"


def send(url: str, data: bytes, headers: dict[str, str]) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read().decode("utf-8", "replace")


def mcp_post(token: str, payload: dict, session_id: str | None = None, with_version: bool = True):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if with_version:
        headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    return send(MCP_URL, json.dumps(payload).encode(), headers)


def show_headers(headers: dict[str, str]) -> None:
    for key, value in sorted(headers.items()):
        if key not in ("set-cookie", "authorization"):
            print(f"  {key}: {value[:200]}")


def print_scopes(token: str) -> None:
    body = urllib.parse.urlencode({"access_token": token}).encode()
    status, _, text = send(
        "https://oauth2.googleapis.com/tokeninfo", body, {"Content-Type": "application/x-www-form-urlencoded"}
    )
    print(f"=== Scope của token (tokeninfo, HTTP {status})")
    try:
        info = json.loads(text)
        print("  scope:", info.get("scope"))
        print("  expires_in:", info.get("expires_in"))
        if info.get("error"):
            print("  error:", info.get("error_description") or info.get("error"))
    except json.JSONDecodeError:
        print("  Không đọc được:", text[:200])


def summarize_list(body: str) -> None:
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        print("  Thân không phải JSON:", body[:300])
        return
    if "error" in data:
        print("  error:", json.dumps(data["error"], ensure_ascii=False)[:800])
    tools = (data.get("result") or {}).get("tools", [])
    print(f"  Số công cụ trong thân: {len(tools)}")
    for t in tools:
        print(f"    - {t.get('name')} (readOnlyHint={(t.get('annotations') or {}).get('readOnlyHint')})")
    extra = {k: v for k, v in data.items() if k not in ("result", "id", "jsonrpc")}
    if extra:
        print("  Trường khác ở cấp ngoài:", json.dumps(extra, ensure_ascii=False)[:500])
    print("  Đuôi của thân (300 ký tự):", body[-300:].replace("\n", " "))


def main() -> None:
    token = get_credentials().token
    print_scopes(token)

    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "probe", "version": "0.1"},
        },
    }
    status, headers, _ = mcp_post(token, init, with_version=False)
    print(f"\n=== initialize: HTTP {status}")
    show_headers(headers)
    if status != 200:
        return
    session_id = headers.get("mcp-session-id")
    print("  session id:", "có" if session_id else "không (máy chủ không dùng session)")

    mcp_post(token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id)

    for label, with_version in (("có MCP-Protocol-Version", True), ("không có MCP-Protocol-Version", False)):
        status, headers, body = mcp_post(token, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session_id, with_version)
        print(f"\n=== tools/list ({label}): HTTP {status}")
        show_headers(headers)
        summarize_list(body)

    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "search_threads", "arguments": {"query": "newer_than:1d", "pageSize": 1}},
    }
    status, headers, body = mcp_post(token, call, session_id)
    print(f"\n=== tools/call search_threads: HTTP {status}")
    show_headers(headers)
    try:
        data = json.loads(body)
        if "error" in data:
            print("  error (JSON-RPC):", json.dumps(data["error"], ensure_ascii=False)[:800])
        else:
            result = data.get("result") or {}
            if result.get("isError"):
                # Chỉ in khi công cụ báo lỗi: đây là thông báo của máy chủ, không phải nội dung thư.
                texts = [c.get("text", "") for c in result.get("content", []) if isinstance(c, dict)]
                print("  Công cụ báo lỗi:", " ".join(texts)[:800])
            else:
                print("  Cấu trúc kết quả (đã che nội dung):")
                print(json.dumps(shape(result), ensure_ascii=False, indent=2)[:1500])
    except json.JSONDecodeError:
        print("  Thân không phải JSON, độ dài", len(body))


if __name__ == "__main__":
    main()