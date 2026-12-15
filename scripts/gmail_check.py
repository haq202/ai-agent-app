#!/usr/bin/env python3
"""Kiểm tra nhanh tích hợp Gmail qua nginx local. Mật khẩu nhập ẩn, không in token.

  python3 scripts/gmail_check.py
"""
import sys
import webbrowser
import getpass
import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("E2E_BASE_URL", "http://localhost:3000")
EMAIL = os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com")


def call(method: str, path: str, token: str | None = None, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, raw.decode("utf-8", "replace")[:200]


def main() -> None:
    password = getpass.getpass(f"Mật khẩu của {EMAIL}: ")
    code, data = call("POST", "/api/auth/login", body={"email": EMAIL, "password": password})
    if code != 200:
        print(f"Đăng nhập thất bại (HTTP {code}): {data}")
        return
    token = data["access_token"]
    print("Đăng nhập: OK")

    code, status = call("GET", "/api/integrations/gmail/status", token)
    print(f"\nGET /gmail/status -> HTTP {code}")
    if code == 200:
        print(f"  configured     = {status['configured']}")
        print(f"  connected      = {status['connected']}")
        print(f"  needs_reauth   = {status['needs_reauth']}")
        print(f"  thread_count   = {status['thread_count']}")
        print(f"  last_sync      = {status['last_sync_at']} ({status['last_sync_status']})")
        if status.get("last_sync_error"):
            print(f"  last_sync_error= {status['last_sync_error']}")
    else:
        print(f"  {status}")
        return

    code, conn = call("POST", "/api/integrations/gmail/connect", token)
    print(f"\nPOST /gmail/connect -> HTTP {code}")
    if code != 200:
        print(f"  {conn}")
        return
    query = urllib.parse.parse_qs(urllib.parse.urlparse(conn["authorization_url"]).query)
    print(f"  redirect_uri = {query['redirect_uri'][0]}")
    print(f"  scope        = {query['scope'][0]}")
    print("\nredirect_uri phải khớp từng ký tự với URI đã thêm vào OAuth client trên Google Cloud.")
    if "--open" in sys.argv:
        print("\nĐang mở trang đồng ý của Google trong trình duyệt...")
        webbrowser.open(conn["authorization_url"])


if __name__ == "__main__":
    main()