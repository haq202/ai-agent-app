import csv
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".html", ".htm", ".csv", ".xlsx"}
ROWS_PER_SEGMENT = 20


@dataclass
class Segment:
    text: str
    location: str  # ví dụ "trang 3", "sheet Data, dòng 1-20"


def _rows_to_segments(header: list[str], rows: list[list[str]], prefix: str) -> list[Segment]:
    segments: list[Segment] = []
    for start in range(0, len(rows), ROWS_PER_SEGMENT):
        block = rows[start : start + ROWS_PER_SEGMENT]
        lines = []
        for row in block:
            pairs = [f"{h}: {v}" for h, v in zip(header, row) if str(v).strip()]
            if pairs:
                lines.append("; ".join(pairs))
        if lines:
            loc = f"{prefix}dòng {start + 1}-{start + len(block)}"
            segments.append(Segment("\n".join(lines), loc))
    return segments


def _parse_pdf(path: Path) -> list[Segment]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        raise ValueError("PDF được mã hóa, không đọc được")
    segments = []
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            segments.append(Segment(text, f"trang {i}"))
    return segments


def _parse_docx(path: Path) -> list[Segment]:
    from docx import Document as DocxDocument

    doc = DocxDocument(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    text = "\n\n".join(parts)
    return [Segment(text, "")] if text.strip() else []


def _parse_text(path: Path) -> list[Segment]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return [Segment(text, "")] if text.strip() else []


def _parse_html(path: Path) -> list[Segment]:
    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n")
    return [Segment(text, "")] if text.strip() else []


def _parse_csv(path: Path) -> list[Segment]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample)
        except csv.Error:
            dialect = csv.excel
        rows = [r for r in csv.reader(f, dialect) if any(c.strip() for c in r)]
    if len(rows) < 2:
        return []
    return _rows_to_segments(rows[0], rows[1:], "")


def _parse_xlsx(path: Path) -> list[Segment]:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    segments: list[Segment] = []
    try:
        for ws in wb.worksheets:
            rows = [
                ["" if c is None else str(c) for c in r]
                for r in ws.iter_rows(values_only=True)
                if any(c is not None and str(c).strip() for c in r)
            ]
            if len(rows) >= 2:
                segments += _rows_to_segments(rows[0], rows[1:], f"sheet {ws.title}, ")
    finally:
        wb.close()
    return segments


_PARSERS = {
    ".pdf": _parse_pdf,
    ".docx": _parse_docx,
    ".txt": _parse_text,
    ".md": _parse_text,
    ".html": _parse_html,
    ".htm": _parse_html,
    ".csv": _parse_csv,
    ".xlsx": _parse_xlsx,
}


def parse_file(path: Path) -> list[Segment]:
    ext = path.suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise ValueError(f"Định dạng không hỗ trợ: {ext}")
    segments = parser(path)
    if not segments:
        raise ValueError("Không trích xuất được văn bản (file rỗng hoặc là PDF scan cần OCR)")
    return segments