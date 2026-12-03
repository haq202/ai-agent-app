#!/usr/bin/env bash
# llm/run.sh - điểm vào duy nhất cho pipeline LLM (chạy native trên Mac, không dùng Docker)
set -euo pipefail
cd "$(dirname "$0")"

activate() {
  if [ ! -f .venv/bin/activate ]; then
    echo "Chưa có .venv. Chạy trước: ./run.sh setup" >&2
    exit 1
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
}

# Đọc một khóa trong config/train.yaml
cfg() {
  python -c "import sys, yaml; print(yaml.safe_load(open('config/train.yaml'))[sys.argv[1]])" "$1"
}

usage() {
  cat <<'EOF'
Dùng: ./run.sh <lệnh> [tham số]
  setup   Tạo .venv và cài mlx-lm[train]
  data    Chuẩn bị dữ liệu: data/raw -> data/processed (train/valid/test.jsonl)
  train   Train QLoRA 4-bit theo config/train.yaml
  eval    Test perplexity + so sánh base vs tuned -> reports/
  fuse    Gộp adapter vào model -> fused_model/
  serve   Chạy mlx_lm.server theo config/serve.env (base | adapter | fused)
EOF
}

cmd="${1:-help}"
shift || true

case "$cmd" in
  setup)
    python3 -m venv .venv
    # shellcheck disable=SC1091
    source .venv/bin/activate
    pip install -U pip
    pip install -r requirements.txt
    echo "Xong. Kiểm tra: mlx_lm.lora --help"
    ;;
  data)
    activate
    python scripts/prepare_data.py "$@"
    ;;
  train)
    activate
    if [ ! -f data/processed/train.jsonl ]; then
      echo "Chưa có data/processed. Chạy trước: ./run.sh data" >&2
      exit 1
    fi
    mlx_lm.lora --config config/train.yaml "$@"
    ;;
  eval)
    activate
    python scripts/eval.py "$@"
    ;;
  fuse)
    activate
    mlx_lm.fuse --model "$(cfg model)" --adapter-path "$(cfg adapter_path)" --save-path fused_model "$@"
    ;;
  serve)
    activate
    set -a
    # shellcheck disable=SC1091
    source config/serve.env
    set +a
    case "$LLM_MODE" in
      base)
        exec mlx_lm.server --model "$(cfg model)" --host "$LLM_HOST" --port "$LLM_PORT"
        ;;
      adapter)
        [ -d "$(cfg adapter_path)" ] || { echo "Chưa có adapter. Chạy ./run.sh train trước." >&2; exit 1; }
        exec mlx_lm.server --model "$(cfg model)" --adapter-path "$(cfg adapter_path)" \
          --host "$LLM_HOST" --port "$LLM_PORT"
        ;;
      fused)
        [ -d "$FUSED_PATH" ] || { echo "Chưa có $FUSED_PATH. Chạy ./run.sh fuse trước." >&2; exit 1; }
        exec mlx_lm.server --model "$FUSED_PATH" --host "$LLM_HOST" --port "$LLM_PORT"
        ;;
      *)
        echo "LLM_MODE phải là base | adapter | fused" >&2
        exit 1
        ;;
    esac
    ;;
  *)
    usage
    ;;
esac