#!/usr/bin/env python3
"""Hỏi agent qua WebSocket, in bảng điểm các đoạn ứng viên và câu trả lời.

  python3 scripts/ask.py "câu hỏi"
  python3 scripts/ask.py "câu hỏi" --titles     # in thêm tiêu đề (chỉ xem trên máy bạn, đừng dán nơi khác)

Mỗi lần chạy tạo một cuộc trò chuyện mới trong danh sách của admin (xóa được ở tab Chat).
"""
import asyncio
import getpass
import json
import os
import sys
import urllib.error
import urllib.request

import websockets

BASE = os.environ.get("E2E_BASE_URL", "http://localhost:3000")
EMAIL = os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com")
SHOW_TITLES = "--titles" in sys.argv


def login(password: str) -> str:
    req = urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"email": EMAIL, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)["access_token"]
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("detail", "")
        except Exception:  # noqa: BLE001
            detail = ""
        sys.exit(f"Đăng nhập thất bại (HTTP {exc.code}): {detail}")


async def ask(token: str, query: str) -> None:
    url = BASE.replace("http", "ws", 1) + "/api/chat/ws"
    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(json.dumps({"type": "auth", "token": token}))
        ready = json.loads(await ws.recv())
        if ready.get("type") != "ready":
            sys.exit(f"WebSocket auth thất bại: {ready}")
        await ws.send(json.dumps({"type": "chat", "query": query, "conversation_id": None}))
        answer: list[str] = []
        while True:
            event = json.loads(await asyncio.wait_for(ws.recv(), 240))
            kind = event["type"]
            if kind == "status":
                print(f"... {event['text']}")
            elif kind == "retrieval":
                print(f"Chế độ: {event.get('mode')} | khoảng thời gian: {event.get('scope') or '-'}")
                print(f"Truy xuất: {event['candidates']} ứng viên (sau lọc điểm sàn và trùng lặp):")
                for p in event.get("pool", []):
                    mark = "CHỌN" if p["picked"] else "bỏ  "
                    title = f" | {p['title']}" if SHOW_TITLES else ""
                    print(f"  #{p['rank']} điểm {p['score']:.2f} | {p['doc']}:{p['chunk']} | {mark}{title}")
            elif kind == "token":
                answer.append(event["content"])
            elif kind == "sources":
                print(f"Nguồn hiển thị cho người dùng: {[s['index'] for s in event['sources']]}")
            elif kind in ("done", "error"):
                print("\nTrả lời:", "".join(answer) or event.get("message"))
                print("fallback:", event.get("used_fallback"))
                return


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit('Dùng: python3 scripts/ask.py "câu hỏi" [--titles]')
    password = os.environ.get("E2E_ADMIN_PASSWORD") or getpass.getpass(f"Mật khẩu của {EMAIL}: ")
    asyncio.run(ask(login(password), args[0]))


if __name__ == "__main__":
    main()