#!/usr/bin/env python3
"""E2E test cho AI Agent App (chạy trên host).

  pip install httpx websockets
  python3 scripts/e2e_test.py                                  # qua nginx local
  E2E_BASE_URL=https://xxx.trycloudflare.com python3 scripts/e2e_test.py --backend-url ""   # qua tunnel

Biến môi trường: E2E_BASE_URL, E2E_ADMIN_EMAIL, E2E_ADMIN_PASSWORD (nếu thiếu sẽ hỏi nhập).
"""
import argparse
import asyncio
import getpass
import io
import json
import os
import sys
import time
import uuid

import httpx
import websockets


class Skip(Exception):
    pass


class Warn(Exception):
    pass


def h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


REFUND_Q = "Khách hàng được hoàn tiền trong bao nhiêu ngày?"
SECRET_Q = "Khi hệ thống ngừng hoạt động thì liên hệ ai?"
CSV_Q = "Bút gel xanh giá bao nhiêu?"
HTML_Q = "Cửa hàng mở cửa lúc mấy giờ?"
OUT_OF_SCOPE_Q = "Mã số hợp đồng của dự án Phoenix là bao nhiêu?"


class E2E:
    def __init__(self, base: str, backend: str, admin_email: str, admin_password: str) -> None:
        self.base = base.rstrip("/")
        self.backend = backend.rstrip("/") if backend else ""
        self.admin_email = admin_email
        self.admin_password = admin_password
        self.run = uuid.uuid4().hex[:8]
        self.admin = httpx.Client(base_url=self.base, timeout=60, follow_redirects=True)
        self.viewer = httpx.Client(base_url=self.base, timeout=60, follow_redirects=True)
        self.admin_token = ""
        self.viewer_token = ""
        self.viewer_id = ""
        self.viewer_email = f"e2e_{self.run}@example.com"
        self.viewer_password = "E2e-pass-1234"
        self.doc_ids: dict[str, str] = {}
        self.doc_names: dict[str, str] = {}
        self.llm_ok = False
        self.refund_events: list[dict] = []
        self.results: list[tuple[str, str, str]] = []

    # ---------- tiện ích ----------
    async def _ws_chat(self, token: str, query: str, conversation_id: str | None, timeout: float) -> list[dict]:
        url = self.base.replace("http", "ws", 1) + "/api/chat/ws"
        events: list[dict] = []
        async with websockets.connect(url, open_timeout=15, max_size=None) as ws:
            await ws.send(json.dumps({"type": "auth", "token": token}))
            ready = json.loads(await asyncio.wait_for(ws.recv(), 15))
            assert ready.get("type") == "ready", f"WebSocket auth thất bại: {ready}"
            await ws.send(json.dumps({"type": "chat", "query": query, "conversation_id": conversation_id}))
            while True:
                event = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                events.append(event)
                if event["type"] in ("done", "error"):
                    break
        return events

    def ws_chat(self, token: str, query: str, conversation_id: str | None = None, timeout: float = 240) -> list[dict]:
        return asyncio.run(self._ws_chat(token, query, conversation_id, timeout))

    @staticmethod
    def sources_of(events: list[dict]) -> list[dict] | None:
        """Các đoạn được chọn sau bước truy xuất (không phụ thuộc việc model có trích dẫn hay không)."""
        for e in events:
            if e["type"] == "retrieval":
                return e["selected"]
        return None

    @staticmethod
    def final_of(events: list[dict]) -> dict:
        return events[-1] if events else {}

    def fixtures(self) -> dict[str, tuple[str, bytes, str, str]]:
        r = self.run
        files: dict[str, tuple[str, bytes, str, str]] = {
            "refund": (
                f"e2e_{r}_refund.txt",
                (
                    "Chính sách hoàn tiền của cửa hàng Hoa Sen: khách hàng được hoàn tiền trong vòng "
                    "14 ngày kể từ ngày mua hàng.\n\nHoa Sen store refund policy: customers can request "
                    "a refund within 14 days of the purchase date."
                ).encode("utf-8"),
                "text/plain",
                "admin,editor,viewer",
            ),
            "secret": (
                f"e2e_{r}_secret.txt",
                (
                    "Quy trình khẩn cấp Kỳ Lân Xanh: khi hệ thống ngừng hoạt động, hãy gọi trưởng nhóm "
                    "vận hành qua số nội bộ 9911.\n\nKy Lan Xanh emergency procedure: when the system is "
                    "down, call the operations lead on internal extension 9911."
                ).encode("utf-8"),
                "text/plain",
                "admin",
            ),
            "csv": (
                f"e2e_{r}_products.csv",
                (
                    "sản_phẩm,giá,mô_tả\n"
                    "Bút gel xanh,12000 đồng,Bút gel mực xanh ngòi 0.5mm\n"
                    "Bút gel đỏ,12000 đồng,Bút gel mực đỏ ngòi 0.5mm\n"
                    "Sổ tay A5,45000 đồng,Sổ tay bìa cứng 200 trang\n"
                ).encode("utf-8"),
                "text/csv",
                "admin,editor,viewer",
            ),
            "html": (
                f"e2e_{r}_hours.html",
                (
                    "<html><body><h1>Giờ mở cửa</h1><p>Cửa hàng Hoa Sen mở cửa từ 8 giờ sáng đến "
                    "5 giờ chiều, từ thứ Hai đến thứ Bảy.</p></body></html>"
                ).encode("utf-8"),
                "text/html",
                "admin,editor,viewer",
            ),
        }
        try:
            from docx import Document

            doc = Document()
            doc.add_paragraph("Quy định đồng phục: nhân viên mặc áo sơ mi trắng vào thứ Hai hằng tuần.")
            buf = io.BytesIO()
            doc.save(buf)
            files["docx"] = (
                f"e2e_{r}_uniform.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "admin,editor,viewer",
            )
        except ImportError:
            pass
        try:
            from openpyxl import Workbook

            wb = Workbook()
            ws = wb.active
            ws.append(["nhân_viên", "phòng_ban"])
            ws.append(["Lan", "Kế toán"])
            ws.append(["Minh", "Kỹ thuật"])
            buf = io.BytesIO()
            wb.save(buf)
            files["xlsx"] = (
                f"e2e_{r}_staff.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "admin,editor,viewer",
            )
        except ImportError:
            pass
        return files

    # ---------- các bước kiểm thử ----------
    def t_health(self) -> None:
        if not self.backend:
            raise Skip("Không có --backend-url (bình thường khi chạy qua tunnel)")
        try:
            r = httpx.get(f"{self.backend}/health", timeout=10)
        except httpx.HTTPError as exc:
            raise Skip(f"Không kết nối được backend trực tiếp: {exc.__class__.__name__}") from exc
        assert r.status_code == 200, f"/health trả {r.status_code}"
        data = httpx.get(f"{self.backend}/health/ready", timeout=15).json()
        assert data.get("postgres") == "ok" and data.get("qdrant") == "ok", f"readiness: {data}"
        self.llm_ok = data.get("llm") == "ok"
        if not self.llm_ok:
            raise Warn("LLM server chưa chạy: các bước sinh câu trả lời sẽ bị bỏ qua")

    def t_frontend_served(self) -> None:
        r = self.admin.get("/")
        assert r.status_code == 200 and 'id="root"' in r.text, f"Frontend không phục vụ đúng (HTTP {r.status_code})"

    def t_login_cookie(self) -> None:
        r = self.admin.post("/api/auth/login", json={"email": self.admin_email, "password": self.admin_password})
        assert r.status_code == 200, f"Đăng nhập admin lỗi {r.status_code}: {r.text[:200]}"
        self.admin_token = r.json()["access_token"]
        raw = next((c for c in r.headers.get_list("set-cookie") if c.startswith("refresh_token=")), None)
        assert raw, "Không thấy Set-Cookie refresh_token"
        attrs = [p.strip().lower() for p in raw.split(";")[1:]]
        assert "httponly" in attrs, f"Thiếu HttpOnly: {attrs}"
        assert "path=/api/auth" in attrs, f"Sai Path: {attrs}"
        assert "samesite=lax" in attrs, f"Sai SameSite: {attrs}"
        if self.base.startswith("https://"):
            assert "secure" in attrs, "Thiếu cờ Secure dù đang truy cập qua HTTPS (kiểm tra X-Forwarded-Proto)"
        else:
            raise Warn("Base URL là HTTP nên chưa kiểm được cờ Secure. Chạy lại với URL tunnel (HTTPS)")

    def t_refresh_cookie(self) -> None:
        r = self.admin.post("/api/auth/refresh")
        assert r.status_code == 200, f"Refresh bằng cookie lỗi {r.status_code}"
        self.admin_token = r.json()["access_token"]
        r2 = httpx.post(f"{self.base}/api/auth/refresh", timeout=15)
        assert r2.status_code == 401, f"Refresh không có cookie phải 401, nhận {r2.status_code}"

    def t_me_admin(self) -> None:
        r = self.admin.get("/api/auth/me", headers=h(self.admin_token))
        assert r.status_code == 200 and r.json()["role"] == "admin", r.text[:200]

    def t_create_viewer(self) -> None:
        r = self.admin.post(
            "/api/users",
            headers=h(self.admin_token),
            json={"email": self.viewer_email, "password": self.viewer_password, "full_name": "E2E Viewer", "role": "viewer"},
        )
        assert r.status_code == 201, f"Tạo viewer lỗi {r.status_code}: {r.text[:200]}"
        self.viewer_id = r.json()["id"]
        r = self.viewer.post("/api/auth/login", json={"email": self.viewer_email, "password": self.viewer_password})
        assert r.status_code == 200, f"Viewer đăng nhập lỗi {r.status_code}"
        self.viewer_token = r.json()["access_token"]

    def t_upload_documents(self) -> None:
        for key, (name, data, ctype, roles) in self.fixtures().items():
            r = self.admin.post(
                "/api/documents",
                headers=h(self.admin_token),
                files={"file": (name, data, ctype)},
                data={"allowed_roles": roles},
            )
            assert r.status_code == 202, f"Upload {name} lỗi {r.status_code}: {r.text[:200]}"
            self.doc_ids[key] = r.json()["id"]
            self.doc_names[key] = name

    def t_documents_ready(self) -> None:
        deadline = time.time() + 240
        current: dict[str, dict | None] = {}
        while time.time() < deadline:
            docs = {d["id"]: d for d in self.admin.get("/api/documents", headers=h(self.admin_token)).json()}
            current = {key: docs.get(i) for key, i in self.doc_ids.items()}
            if all(d and d["status"] != "processing" for d in current.values()):
                break
            time.sleep(3)
        bad = []
        for key, d in current.items():
            if not d or d["status"] != "ready":
                bad.append(f"{self.doc_names[key]}: {d['status'] if d else 'mất'} {d.get('error') if d else ''}")
        assert not bad, "; ".join(bad)

    def t_viewer_visibility(self) -> None:
        docs = self.viewer.get("/api/documents", headers=h(self.viewer_token)).json()
        names = {d["filename"] for d in docs}
        assert self.doc_names["refund"] in names, "Viewer phải thấy tài liệu công khai"
        assert self.doc_names["secret"] not in names, "Viewer thấy tài liệu chỉ dành cho admin"

    def t_viewer_forbidden(self) -> None:
        r = self.viewer.get("/api/users", headers=h(self.viewer_token))
        assert r.status_code == 403, f"/api/users với viewer phải 403, nhận {r.status_code}"
        r = self.viewer.post(
            "/api/documents",
            headers=h(self.viewer_token),
            files={"file": ("x.txt", b"x", "text/plain")},
            data={"allowed_roles": "admin"},
        )
        assert r.status_code == 403, f"Upload với viewer phải 403, nhận {r.status_code}"
        r = self.viewer.get("/api/integrations/gmail/status", headers=h(self.viewer_token))
        assert r.status_code == 403, f"Trang tích hợp Gmail với viewer phải 403, nhận {r.status_code}"

    def t_rag_retrieval_txt(self) -> None:
        self.refund_events = self.ws_chat(self.admin_token, REFUND_Q)
        src = self.sources_of(self.refund_events)
        assert src, "Không có nguồn nào vượt min_score cho câu hỏi hoàn tiền"
        assert any(self.doc_names["refund"] == s["filename"] for s in src), (
            f"Không thấy file refund trong nguồn: {[(s['filename'], s['score']) for s in src]}"
        )

    def t_llm_generation(self) -> None:
        last = self.final_of(self.refund_events)
        if last.get("type") == "error":
            if not self.llm_ok:
                raise Skip("LLM chưa chạy")
            raise AssertionError(f"Sinh câu trả lời lỗi: {last.get('message')}")
        assert last.get("type") == "done", f"Luồng không kết thúc bằng done: {last}"
        text = "".join(e["content"] for e in self.refund_events if e["type"] == "token").strip()
        assert text, "Câu trả lời rỗng"
        if "14" not in text:
            raise Warn(f"Câu trả lời không chứa '14' (chất lượng model): {text[:120]!r}")

    def t_rag_retrieval_csv(self) -> None:
        src = self.sources_of(self.ws_chat(self.admin_token, CSV_Q)) or []
        assert any(self.doc_names["csv"] == s["filename"] for s in src), (
            f"Không thấy file CSV trong nguồn: {[(s['filename'], s['score']) for s in src]}"
        )

    def t_rag_retrieval_html(self) -> None:
        src = self.sources_of(self.ws_chat(self.admin_token, HTML_Q)) or []
        assert any(self.doc_names["html"] == s["filename"] for s in src), (
            f"Không thấy file HTML trong nguồn: {[(s['filename'], s['score']) for s in src]}"
        )

    def t_permission_viewer(self) -> None:
        events = self.ws_chat(self.viewer_token, SECRET_Q)
        src = self.sources_of(events) or []
        leaked = [
            s["filename"]
            for s in src
            if s["doc_id"] == self.doc_ids["secret"] or s["filename"] == self.doc_names["secret"]
        ]
        assert not leaked, f"Viewer nhận được tài liệu không được phép: {leaked}"

    def t_permission_admin(self) -> None:
        src = self.sources_of(self.ws_chat(self.admin_token, SECRET_Q)) or []
        assert any(self.doc_names["secret"] == s["filename"] for s in src), (
            f"Admin phải thấy tài liệu bí mật: {[(s['filename'], s['score']) for s in src]}"
        )

    def t_fallback(self) -> None:
        events = self.ws_chat(self.admin_token, OUT_OF_SCOPE_Q)
        last = self.final_of(events)
        assert last.get("type") == "done" and last.get("used_fallback") is True, (
            f"Câu hỏi ngoài phạm vi phải rơi vào fallback: {last}; nguồn: {self.sources_of(events)}"
        )

    def t_conversations(self) -> None:
        ev1 = self.ws_chat(self.admin_token, "Giá trị hợp đồng dự án Phoenix là bao nhiêu?")
        conv = next((e for e in ev1 if e["type"] == "conversation"), None)
        assert conv, "Thiếu sự kiện conversation ở tin nhắn đầu"
        cid = conv["id"]
        if not self.final_of(ev1).get("used_fallback"):
            raise Skip("Câu hỏi không rơi vào fallback nên cần LLM; bỏ qua phần kiểm lịch sử")
        ev2 = self.ws_chat(self.admin_token, "Thời hạn của hợp đồng đó là bao lâu?", conversation_id=cid)
        assert not any(e["type"] == "conversation" for e in ev2), "Tin nhắn thứ hai không được tạo hội thoại mới"
        listed = [c["id"] for c in self.admin.get("/api/chat/conversations", headers=h(self.admin_token)).json()]
        assert cid in listed, "Hội thoại không có trong danh sách"
        msgs = self.admin.get(f"/api/chat/conversations/{cid}/messages", headers=h(self.admin_token)).json()
        roles = [m["role"] for m in msgs]
        assert roles == ["user", "assistant", "user", "assistant"], f"Thứ tự tin nhắn sai: {roles}"
        r = self.viewer.get(f"/api/chat/conversations/{cid}/messages", headers=h(self.viewer_token))
        assert r.status_code == 404, f"User khác phải nhận 404, nhận {r.status_code}"
        r = self.admin.patch(f"/api/chat/conversations/{cid}", headers=h(self.admin_token), json={"title": "E2E đổi tên"})
        assert r.status_code == 200 and r.json()["title"] == "E2E đổi tên", r.text[:200]
        r = self.admin.delete(f"/api/chat/conversations/{cid}", headers=h(self.admin_token))
        assert r.status_code == 204, f"Xóa hội thoại lỗi {r.status_code}"
        r = self.admin.get(f"/api/chat/conversations/{cid}/messages", headers=h(self.admin_token))
        assert r.status_code == 404, "Hội thoại đã xóa vẫn truy cập được"

    def t_sse(self) -> None:
        if "trycloudflare.com" in self.base:
            raise Skip("Quick Tunnel không hỗ trợ SSE; giao diện dùng WebSocket")
        with self.admin.stream(
            "POST", "/api/chat/stream", headers=h(self.admin_token), json={"query": "Thủ đô của nước Ý là gì?"}
        ) as r:
            assert r.status_code == 200, f"SSE trả {r.status_code}"
            got_done = any(line.strip() == "data: [DONE]" for line in r.iter_lines())
        assert got_done, "SSE không kết thúc bằng [DONE]"

    def t_delete_document_removes_vectors(self) -> None:
        r = self.admin.delete(f"/api/documents/{self.doc_ids['secret']}", headers=h(self.admin_token))
        assert r.status_code == 204, f"Xóa tài liệu lỗi {r.status_code}"
        del self.doc_ids["secret"]
        src = self.sources_of(self.ws_chat(self.admin_token, SECRET_Q)) or []
        assert not any("secret" in s["filename"] and self.run in s["filename"] for s in src), (
            "Vector của tài liệu đã xóa vẫn còn trong Qdrant"
        )

    def t_change_password(self) -> None:
        old_refresh = self.viewer.cookies.get("refresh_token")
        assert old_refresh, "Viewer không có cookie refresh_token"
        r = self.viewer.post(
            "/api/auth/change-password",
            headers=h(self.viewer_token),
            json={"current_password": "sai-mat-khau", "new_password": "E2e-pass-5678"},
        )
        assert r.status_code == 400, f"Sai mật khẩu hiện tại phải 400, nhận {r.status_code}"
        r = self.viewer.post(
            "/api/auth/change-password",
            headers=h(self.viewer_token),
            json={"current_password": self.viewer_password, "new_password": "E2e-pass-5678"},
        )
        assert r.status_code == 200, f"Đổi mật khẩu lỗi {r.status_code}: {r.text[:200]}"
        new_token = r.json()["access_token"]
        assert self.viewer.get("/api/auth/me", headers=h(self.viewer_token)).status_code == 401, "Access token cũ phải bị vô hiệu"
        r = httpx.post(f"{self.base}/api/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}, timeout=15)
        assert r.status_code == 401, f"Refresh token cũ phải bị vô hiệu, nhận {r.status_code}"
        assert self.viewer.get("/api/auth/me", headers=h(new_token)).status_code == 200, "Token mới phải dùng được"
        self.viewer_token = new_token

    def t_login_rate_limit(self) -> None:
        email = f"nouser_{self.run}@example.com"
        codes = []
        for _ in range(6):
            r = httpx.post(
                f"{self.base}/api/auth/login", json={"email": email, "password": "sai-mat-khau-1"}, timeout=15
            )
            codes.append(r.status_code)
        assert codes[:5] == [401] * 5 and codes[5] == 429, f"Chuỗi mã trả về: {codes} (kỳ vọng 5x401 rồi 429)"

    def t_logout(self) -> None:
        r = self.admin.post("/api/auth/logout")
        assert r.status_code == 204, f"Logout trả {r.status_code}"
        r = self.admin.post("/api/auth/refresh")
        assert r.status_code == 401, f"Sau logout, refresh phải 401, nhận {r.status_code}"

    # ---------- chạy ----------
    def cleanup(self) -> None:
        try:
            for doc_id in self.doc_ids.values():
                self.admin.delete(f"/api/documents/{doc_id}", headers=h(self.admin_token))
            if self.viewer_id:
                self.admin.patch(f"/api/users/{self.viewer_id}", headers=h(self.admin_token), json={"is_active": False})
        except httpx.HTTPError as exc:
            print(f"[WARN] Dọn dẹp chưa hoàn tất: {exc}")

    def run_all(self) -> int:
        steps = [
            ("Health (backend trực tiếp)", self.t_health, False),
            ("Frontend được nginx phục vụ", self.t_frontend_served, False),
            ("Đăng nhập admin và cookie refresh", self.t_login_cookie, True),
            ("Refresh bằng cookie", self.t_refresh_cookie, True),
            ("GET /me trả đúng role", self.t_me_admin, True),
            ("Tạo user viewer và đăng nhập", self.t_create_viewer, True),
            ("Upload TXT/CSV/HTML(/DOCX/XLSX)", self.t_upload_documents, True),
            ("Tài liệu chuyển sang ready", self.t_documents_ready, False),
            ("Viewer không thấy tài liệu của admin", self.t_viewer_visibility, False),
            ("Viewer bị chặn quản trị và upload", self.t_viewer_forbidden, False),
            ("Retrieval TXT (WebSocket)", self.t_rag_retrieval_txt, False),
            ("Sinh câu trả lời qua LLM", self.t_llm_generation, False),
            ("Retrieval CSV", self.t_rag_retrieval_csv, False),
            ("Retrieval HTML", self.t_rag_retrieval_html, False),
            ("Phân quyền: viewer rơi vào fallback", self.t_permission_viewer, False),
            ("Phân quyền: admin thấy tài liệu bí mật", self.t_permission_admin, False),
            ("Fallback khi ngoài phạm vi", self.t_fallback, False),
            ("Hội thoại: tạo, nối tiếp, cô lập, đổi tên, xóa", self.t_conversations, False),
            ("SSE kết thúc bằng [DONE]", self.t_sse, False),
            ("Xóa tài liệu xóa luôn vector", self.t_delete_document_removes_vectors, False),
            ("Đổi mật khẩu vô hiệu phiên cũ", self.t_change_password, False),
            ("Giới hạn đăng nhập sai (5 lần)", self.t_login_rate_limit, False),
            ("Logout xóa cookie refresh", self.t_logout, False),
        ]
        try:
            for name, fn, critical in steps:
                try:
                    fn()
                    status, note = "PASS", ""
                except Skip as exc:
                    status, note = "SKIP", str(exc)
                except Warn as exc:
                    status, note = "WARN", str(exc)
                except AssertionError as exc:
                    status, note = "FAIL", str(exc)
                except Exception as exc:  # noqa: BLE001
                    status, note = "FAIL", f"{exc.__class__.__name__}: {exc}"
                self.results.append((status, name, note))
                print(f"[{status}] {name}" + (f"\n        -> {note}" if note else ""), flush=True)
                if status == "FAIL" and critical:
                    print("Dừng sớm: bước nền tảng thất bại.")
                    break
        finally:
            self.cleanup()

        counts = {s: sum(1 for r in self.results if r[0] == s) for s in ("PASS", "WARN", "SKIP", "FAIL")}
        print(f"\nTổng kết: {counts['PASS']} PASS, {counts['WARN']} WARN, {counts['SKIP']} SKIP, {counts['FAIL']} FAIL")
        return 1 if counts["FAIL"] else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=os.environ.get("E2E_BASE_URL", "http://localhost:3000"))
    ap.add_argument("--backend-url", default="http://localhost:8000", help='Để "" để bỏ qua kiểm tra health trực tiếp')
    ap.add_argument("--admin-email", default=os.environ.get("E2E_ADMIN_EMAIL", "admin@example.com"))
    args = ap.parse_args()
    password = os.environ.get("E2E_ADMIN_PASSWORD") or getpass.getpass("Mật khẩu admin: ")
    sys.exit(E2E(args.base_url, args.backend_url, args.admin_email, password).run_all())


if __name__ == "__main__":
    main()