#!/usr/bin/env python3
"""Hỏi agent qua WebSocket, in nguồn kèm điểm và câu trả lời (không cần mở giao diện).

  python3 scripts/ask.py "SOTATEK đã phản hồi hồ sơ của tôi chưa?"

Mỗi lần chạy tạo một cuộc trò chuyện mới trong danh sách của admin (xóa được ở tab Chat).
"""
import asyncio
import getpass
import json
import os
import sys
import urllib.request

import websockets

BASE = os.environ.get("E2E_BASE_URL", "http://localhost:3000")
EMAIL = os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com")


def login(password: str) -> str:
    req = urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"email": EMAIL, "password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)["access_token"]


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
            if event["type"] == "sources":
                print(f"Nguồn ({len(event['sources'])}):")
                for s in event["sources"]:
                    print(f"  [{s['index']}] điểm {s['score']:.2f} | {s['filename'][:60]} | {s['location'][:50]}")
            elif event["type"] == "token":
                answer.append(event["content"])
            elif event["type"] in ("done", "error"):
                print("\nTrả lời:", "".join(answer) or event.get("message"))
                print("fallback:", event.get("used_fallback"))
                return


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit('Dùng: python3 scripts/ask.py "câu hỏi"')
    password = os.environ.get("E2E_ADMIN_PASSWORD") or getpass.getpass(f"Mật khẩu của {EMAIL}: ")
    asyncio.run(ask(login(password), sys.argv[1]))


if __name__ == "__main__":
    main()