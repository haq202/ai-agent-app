import re

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。])\s+")


def _hard_cut(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _split_long(paragraph: str, size: int) -> list[str]:
    pieces: list[str] = []
    buf = ""
    for sentence in _SENTENCE_SPLIT.split(paragraph):
        if len(sentence) > size:
            if buf:
                pieces.append(buf)
                buf = ""
            pieces.extend(_hard_cut(sentence, size))
        elif len(buf) + len(sentence) + 1 <= size:
            buf = f"{buf} {sentence}".strip()
        else:
            pieces.append(buf)
            buf = sentence
    if buf:
        pieces.append(buf)
    return pieces


def _overlap_tail(text: str, overlap: int) -> str:
    if overlap <= 0:
        return ""
    tail = text[-overlap:]
    idx = tail.find(" ")
    return tail[idx + 1 :] if idx != -1 else tail


def split_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Chunk theo đoạn văn, gộp tới `size` ký tự, có overlap ở ranh giới từ.
    Chunk có thể dài hơn `size` tối đa khoảng `overlap` ký tự do phần overlap."""
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]

    pieces: list[str] = []
    for p in paragraphs:
        pieces.extend(_split_long(p, size) if len(p) > size else [p])

    chunks: list[str] = []
    buf = ""
    for piece in pieces:
        if not buf:
            buf = piece
        elif len(buf) + len(piece) + 2 <= size:
            buf = f"{buf}\n\n{piece}"
        else:
            chunks.append(buf)
            tail = _overlap_tail(buf, overlap)
            buf = f"{tail}\n\n{piece}" if tail else piece
    if buf.strip():
        chunks.append(buf)
    return chunks