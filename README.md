# AI Agent App

Llama 8B (MLX, QLoRA 4-bit) + RAG (LangGraph, Qdrant) + FastAPI + React, chạy bằng Docker và truy cập từ xa qua Cloudflare Tunnel.

## Kiến trúc
- LLM chạy native trên Mac bằng `mlx_lm.server` (cổng 8080), vì MLX không dùng được GPU trong Docker.
- Còn lại chạy trong Docker: postgres, qdrant, backend (FastAPI), frontend (nginx + React), cloudflared.

## Chạy lần đầu
```bash
cp .env.example .env
# Điền JWT_SECRET (openssl rand -hex 32), ADMIN_PASSWORD, POSTGRES_PASSWORD
cd llm && ./run.sh setup && cd ..
```

## Chạy hằng ngày
```bash
# Terminal 1: LLM server (giữ mở)
cd llm && ./run.sh serve

# Terminal 2: toàn bộ phần còn lại
docker compose up -d --build
./scripts/status.sh        # xem trạng thái và URL (local + tunnel)
```
Mở `http://localhost:3000`, hoặc URL tunnel hiện ở cuối `status.sh`.

## Tunnel
- `COMPOSE_PROFILES=quick` (mặc định): không cần domain, URL `*.trycloudflare.com` đổi mỗi lần chạy lại.
- `COMPOSE_PROFILES=named`: dùng domain riêng. Tạo tunnel trong Cloudflare Zero Trust (Networks, Tunnels), chọn Docker để lấy token, dán vào `TUNNEL_TOKEN`, rồi thêm Public Hostname trỏ tới `http://frontend:80`.
- Đổi profile xong chạy lại `docker compose up -d`.

## Đổi chủ đề
1. Đặt dữ liệu train vào `llm/data/raw/` và sửa `llm/config/train.yaml` (model, siêu tham số).
2. Sửa `config/domain.yaml` (system prompt, thông điệp fallback, ngưỡng retrieval).
3. `cd llm && ./run.sh data && ./run.sh train && ./run.sh eval`, rồi chọn `LLM_MODE` trong `llm/config/serve.env`.
Không cần sửa code backend hay frontend.

## Sự cố thường gặp
- `llm: unreachable` ở `/health/ready`: chưa chạy `./run.sh serve`.
- Cổng 8080 bận: tắt tiến trình cũ (`lsof -nP -iTCP:8080 -sTCP:LISTEN`).
- Quên mật khẩu admin: xóa volume DB (`docker compose down -v` mất toàn bộ dữ liệu) hoặc đổi trực tiếp trong DB.
- Máy Mac ngủ sẽ làm tunnel và LLM ngừng; dùng `caffeinate -d` nếu cần chạy liên tục.

## Sinh khoá TOKEN_ENCRYPTION_KEY
docker compose exec backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"