#!/usr/bin/env python3
"""Chuyển dữ liệu thô (JSONL/CSV) sang định dạng chat của mlx_lm: train/valid/test.jsonl.

Mỗi bản ghi thô cần: instruction, response.
Tùy chọn: context (chuỗi hoặc danh sách chuỗi), source (tên file nguồn), system.
Nếu có context, prompt được dựng giống hệt backend (Ngữ cảnh/Context + Câu hỏi/Question).
"""
import argparse
import csv
import json
import random
import re
import sys
from pathlib import Path

import yaml

VI_CHARS = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)


def detect_lang(text: str) -> str:
    return "vi" if VI_CHARS.search(text) else "en"


def pick(mapping: dict, lang: str) -> str:
    return mapping.get(lang) or mapping.get("en") or next(iter(mapping.values()))


def iter_records(paths: list[Path]):
    for p in paths:
        if p.suffix == ".jsonl":
            with p.open(encoding="utf-8") as f:
                for i, line in enumerate(f, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError as exc:
                        sys.exit(f"Lỗi JSON ở {p}:{i}: {exc}")
        elif p.suffix == ".csv":
            with p.open(encoding="utf-8-sig", newline="") as f:
                yield from csv.DictReader(f)
        else:
            print(f"Bỏ qua {p} (chỉ hỗ trợ .jsonl và .csv)", file=sys.stderr)


def build_example(rec: dict, domain: dict) -> dict | None:
    instruction = str(rec.get("instruction") or "").strip()
    response = str(rec.get("response") or "").strip()
    if not instruction or not response:
        return None

    lang = detect_lang(instruction)
    context = rec.get("context")
    if isinstance(context, str):
        context = [context] if context.strip() else []
    system = str(rec.get("system") or "").strip()

    if context:
        source = str(rec.get("source") or "document.txt")
        blocks = [f"[{i}] {source}\n{c}" for i, c in enumerate(context, start=1)]
        label, q_label = ("Ngữ cảnh", "Câu hỏi") if lang == "vi" else ("Context", "Question")
        user = f"{label}:\n" + "\n\n".join(blocks) + f"\n\n{q_label}: {instruction}"
        system = system or pick(domain["system_prompt"], lang)
    else:
        user = instruction
        system = system or pick(domain["direct_prompt"], lang)

    return {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
            {"role": "assistant", "content": response},
        ]
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--raw", default="data/raw", help="Thư mục hoặc file .jsonl/.csv")
    ap.add_argument("--out", default="data/processed")
    ap.add_argument("--domain", default="../config/domain.yaml")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--valid-ratio", type=float, default=0.1)
    ap.add_argument("--test-ratio", type=float, default=0.1)
    ap.add_argument("--min-eval", type=int, default=2, help="Số mẫu tối thiểu cho valid và test")
    ap.add_argument("--max-seq-length", type=int, default=1024)
    args = ap.parse_args()

    raw = Path(args.raw)
    if raw.is_dir():
        paths = sorted(p for p in raw.iterdir() if p.suffix in (".jsonl", ".csv"))
    elif raw.exists():
        paths = [raw]
    else:
        sys.exit(f"Không tìm thấy {raw}")
    if not paths:
        sys.exit(f"Không có file .jsonl/.csv trong {raw}")

    domain = yaml.safe_load(Path(args.domain).read_text(encoding="utf-8"))

    seen: set[tuple[str, str]] = set()
    examples: list[dict] = []
    skipped = 0
    for rec in iter_records(paths):
        key = (str(rec.get("instruction", "")).strip(), str(rec.get("response", "")).strip())
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        ex = build_example(rec, domain)
        if ex is None:
            skipped += 1
            continue
        examples.append(ex)

    n = len(examples)
    n_valid = max(args.min_eval, round(n * args.valid_ratio))
    n_test = max(args.min_eval, round(n * args.test_ratio))
    if n < n_valid + n_test + 1:
        sys.exit(f"Chỉ có {n} mẫu hợp lệ, cần ít nhất {n_valid + n_test + 1} để chia train/valid/test.")

    random.Random(args.seed).shuffle(examples)
    valid = examples[:n_valid]
    test = examples[n_valid : n_valid + n_test]
    train = examples[n_valid + n_test :]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_jsonl(out / "train.jsonl", train)
    write_jsonl(out / "valid.jsonl", valid)
    write_jsonl(out / "test.jsonl", test)

    # Cảnh báo gần đúng: ~3 ký tự/token. Mẫu quá dài sẽ bị cắt khi train.
    too_long = sum(
        1 for e in examples if sum(len(m["content"]) for m in e["messages"]) > args.max_seq_length * 3
    )
    print(f"Hợp lệ: {n} | bỏ qua (trùng/thiếu trường): {skipped}")
    print(f"train={len(train)} valid={len(valid)} test={len(test)} -> {out}/")
    langs = {"vi": 0, "en": 0}
    for e in examples:
        langs[detect_lang(e["messages"][1]["content"])] += 1
    print(f"Ngôn ngữ câu hỏi: vi={langs['vi']} en={langs['en']}")
    if too_long:
        print(f"CẢNH BÁO: ~{too_long} mẫu có thể dài hơn max_seq_length={args.max_seq_length} token.")


if __name__ == "__main__":
    main()