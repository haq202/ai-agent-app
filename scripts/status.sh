#!/usr/bin/env bash
# Xem nhanh trạng thái hệ thống và URL truy cập
cd "$(dirname "$0")/.."

port="3000"
if [ -f .env ]; then
  p=$(grep -E '^FRONTEND_PORT=' .env | head -1 | cut -d= -f2)
  [ -n "${p:-}" ] && port="$p"
fi

echo "== Containers =="
docker compose ps
echo
echo "== Backend /health/ready =="
curl -s http://localhost:8000/health/ready || echo "Backend không phản hồi"
echo
echo
echo "== LLM server trên host =="
code=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/v1/models || true)
if [ "$code" = "200" ]; then
  echo "OK (HTTP 200)"
else
  echo "Chưa chạy hoặc lỗi (HTTP $code). Bật bằng: cd llm && ./run.sh serve"
fi
echo
echo "== URL =="
echo "Local : http://localhost:${port}"
url=$(docker compose logs --no-log-prefix cloudflared-quick 2>/dev/null \
  | grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)
if [ -n "$url" ]; then
  echo "Tunnel: $url"
else
  echo "Tunnel: (chưa có URL quick tunnel; nếu dùng profile quick, xem: docker compose logs cloudflared-quick)"
fi