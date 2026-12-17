import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.rag.textutil import norm

_LATEST = re.compile(r"\b(moi nhat|gan nhat|moi day|gan day|latest|most recent|newest|recent|recently)\b")
_COUNT = re.compile(r"\b(\d{1,2})\s*(?:mail|mails|email|emails|thu|thread|tin|message|messages)\b")


@dataclass(frozen=True)
class TimeScope:
    after_ms: int | None = None   # gồm mốc này
    before_ms: int | None = None  # không gồm mốc này
    latest: bool = False          # người dùng muốn "mới nhất"
    count: int | None = None      # "3 mail mới nhất"
    label: str = ""               # mô tả khoảng thời gian, đưa cho model

    @property
    def has_range(self) -> bool:
        return self.after_ms is not None or self.before_ms is not None


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _next_month(d: datetime) -> datetime:
    return d.replace(year=d.year + 1, month=1) if d.month == 12 else d.replace(month=d.month + 1)


def _prev_month(d: datetime) -> datetime:
    return d.replace(year=d.year - 1, month=12) if d.month == 1 else d.replace(month=d.month - 1)


def _is_midnight(d: datetime) -> bool:
    return d.hour == 0 and d.minute == 0 and d.second == 0


def _describe(a: datetime, b: datetime) -> str:
    if _is_midnight(a) and _is_midnight(b):
        last = b - timedelta(days=1)
        return f"{a:%d/%m/%Y}" if a.date() == last.date() else f"{a:%d/%m/%Y} đến {last:%d/%m/%Y}"
    return f"{a:%d/%m/%Y %H:%M} đến {b:%d/%m/%Y %H:%M}"


def parse_time_scope(query: str, now: datetime) -> TimeScope:
    """Hiểu các cụm thời gian phổ biến (tiếng Việt, có hoặc không dấu, và tiếng Anh) bằng quy tắc xác định."""
    q = norm(query)
    latest = bool(_LATEST.search(q))
    count = None
    cm = _COUNT.search(q)
    if cm and latest:
        count = max(1, min(int(cm.group(1)), 8))

    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    after: datetime | None = None
    before: datetime | None = None

    rel = re.search(r"\b(\d{1,3})\s*(ngay|tuan|thang)\s*(?:qua|gan day|truoc|vua qua)\b", q) or re.search(
        r"\b(?:last|past)\s*(\d{1,3})\s*(day|week|month)s?\b", q
    )
    if re.search(r"\bhom nay\b|\btoday\b", q):
        after, before = today, today + timedelta(days=1)
    elif re.search(r"\bhom qua\b|\byesterday\b", q):
        after, before = today - timedelta(days=1), today
    elif rel:
        n, unit = int(rel.group(1)), rel.group(2)
        days = n * (7 if unit in ("tuan", "week") else 30 if unit in ("thang", "month") else 1)
        after, before = now - timedelta(days=days), now
    elif re.search(r"\btuan nay\b|\bthis week\b", q):
        start = today - timedelta(days=today.weekday())
        after, before = start, start + timedelta(days=7)
    elif re.search(r"\btuan truoc\b|\btuan qua\b|\blast week\b", q):
        start = today - timedelta(days=today.weekday() + 7)
        after, before = start, start + timedelta(days=7)
    elif re.search(r"\bthang nay\b|\bthis month\b", q):
        start = today.replace(day=1)
        after, before = start, _next_month(start)
    elif re.search(r"\bthang truoc\b|\bthang qua\b|\blast month\b", q):
        end = today.replace(day=1)
        after, before = _prev_month(end), end
    else:
        day = re.search(
            r"\bngay\s*(\d{1,2})\s*(?:/|-|\.|thang)\s*(\d{1,2})(?:\s*(?:/|-|\.|nam)\s*(\d{4}))?\b", q
        ) or re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", q)
        if day:
            d, mo = int(day.group(1)), int(day.group(2))
            y = int(day.group(3)) if day.group(3) else now.year
            try:
                start = today.replace(year=y, month=mo, day=d)
                after, before = start, start + timedelta(days=1)
            except ValueError:
                pass
        else:
            month = re.search(r"\bthang\s*(\d{1,2})(?:\s*(?:/|nam)\s*(\d{4}))?\b", q)
            if month and 1 <= int(month.group(1)) <= 12:
                y = int(month.group(2)) if month.group(2) else now.year
                start = today.replace(year=y, month=int(month.group(1)), day=1)
                after, before = start, _next_month(start)

    return TimeScope(
        after_ms=_ms(after) if after else None,
        before_ms=_ms(before) if before else None,
        latest=latest,
        count=count,
        label=_describe(after, before) if after and before else "",
    )