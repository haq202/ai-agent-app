#!/usr/bin/env python3
"""Đánh giá: test perplexity của adapter + so sánh base vs tuned trên test.jsonl.

Báo cáo ghi vào reports/eval_<thời gian>.md
"""
import argparse
import gc
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

VI_CHARS = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)


def detect_lang(text: str) -> str:
    return "vi" if VI_CHARS.search(text) else "en"


def load_cases(data_dir: str, limit: int) -> list[dict]:
    path = Path(data_dir) / "test.jsonl"
    if not path.exists():
        sys.exit(f"Không thấy {path}. Chạy ./run.sh data trước.")
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        msgs = json.loads(line)["messages"]
        if msgs[-1]["role"] == "assistant":
            cases.append({"prompt": msgs[:-1], "expected": msgs[-1]["content"]})
    return cases[:limit]


def test_perplexity(cfg: dict) -> tuple[float, float] | None:
    test_path = Path(cfg["data"]) / "test.jsonl"
    n_test = sum(1 for line in test_path.read_text(encoding="utf-8").splitlines() if line.strip())
    # batch_size không được lớn hơn số mẫu test, nếu không mlx_lm sẽ báo lỗi
    batch_size = max(1, min(int(cfg.get("batch_size", 1)), n_test))
    cmd = [
        "mlx_lm.lora", "--model", cfg["model"], "--adapter-path", cfg["adapter_path"],
        "--data", cfg["data"], "--batch-size", str(batch_size), "--mask-prompt", "--test",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    m = re.search(r"Test loss\s+(\d+(?:\.\d+)?),\s*Test ppl\s+(\d+(?:\.\d+)?)", out)
    if m:
        return float(m.group(1)), float(m.group(2))
    print("Không đọc được test loss/ppl. 10 dòng cuối của log:", file=sys.stderr)
    print("\n".join(out.strip().splitlines()[-10:]), file=sys.stderr)
    return None


def generate_all(model_path: str, adapter_path: str | None, cases: list[dict], max_tokens: int) -> list[str]:
    from mlx_lm import generate, load

    if adapter_path:
        model, tokenizer = load(model_path, adapter_path=adapter_path)
    else:
        model, tokenizer = load(model_path)
    outputs = []
    for i, case in enumerate(cases, start=1):
        prompt = tokenizer.apply_chat_template(case["prompt"], add_generation_prompt=True, tokenize=False)
        text = generate(model, tokenizer, prompt=prompt, max_tokens=max_tokens)
        outputs.append(text.strip())
        print(f"  [{i}/{len(cases)}] xong", flush=True)
    del model, tokenizer
    gc.collect()
    return outputs


def lang_match_rate(cases: list[dict], outputs: list[str]) -> float:
    if not cases:
        return 0.0
    ok = sum(1 for c, o in zip(cases, outputs) if detect_lang(c["prompt"][-1]["content"]) == detect_lang(o))
    return ok / len(cases)


def avg_len(outputs: list[str]) -> float:
    return sum(len(o) for o in outputs) / max(1, len(outputs))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/train.yaml")
    ap.add_argument("--limit", type=int, default=10, help="Số mẫu test tối đa để sinh văn bản")
    ap.add_argument("--max-tokens", type=int, default=200)
    ap.add_argument("--skip-base", action="store_true", help="Bỏ qua model gốc (nhanh hơn)")
    ap.add_argument("--skip-ppl", action="store_true")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if not Path(cfg["adapter_path"]).exists():
        sys.exit("Chưa có adapter. Chạy ./run.sh train trước.")
    cases = load_cases(cfg["data"], args.limit)
    if not cases:
        sys.exit("test.jsonl rỗng.")

    ppl = None
    if not args.skip_ppl:
        print("Đang tính test perplexity...")
        ppl = test_perplexity(cfg)

    print("Sinh văn bản bằng model đã tune...")
    tuned = generate_all(cfg["model"], cfg["adapter_path"], cases, args.max_tokens)
    base: list[str] | None = None
    if not args.skip_base:
        print("Sinh văn bản bằng model gốc...")
        base = generate_all(cfg["model"], None, cases, args.max_tokens)

    lines = [f"# Báo cáo đánh giá ({time.strftime('%Y-%m-%d %H:%M')})", ""]
    lines.append(f"- Model: `{cfg['model']}`")
    lines.append(f"- Adapter: `{cfg['adapter_path']}`")
    if ppl:
        lines.append(f"- Test loss: {ppl[0]:.4f} | Test perplexity: {ppl[1]:.4f}")
    lines.append(f"- Số mẫu sinh văn bản: {len(cases)}")
    lines.append(f"- Đúng ngôn ngữ (tuned): {lang_match_rate(cases, tuned):.0%}, độ dài TB: {avg_len(tuned):.0f} ký tự")
    if base is not None:
        lines.append(f"- Đúng ngôn ngữ (base): {lang_match_rate(cases, base):.0%}, độ dài TB: {avg_len(base):.0f} ký tự")
    lines.append("")
    for i, case in enumerate(cases):
        lines += [
            f"## Mẫu {i + 1}",
            f"**Câu hỏi:**\n\n{case['prompt'][-1]['content']}\n",
            f"**Kỳ vọng:**\n\n{case['expected']}\n",
            f"**Tuned:**\n\n{tuned[i]}\n",
        ]
        if base is not None:
            lines.append(f"**Base:**\n\n{base[i]}\n")

    Path("reports").mkdir(exist_ok=True)
    report = Path("reports") / f"eval_{time.strftime('%Y%m%d_%H%M%S')}.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:9]))
    print(f"\nBáo cáo đầy đủ: llm/{report}")


if __name__ == "__main__":
    main()