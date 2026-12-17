import re
import unicodedata
from datetime import datetime, timezone as dt_timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_VI_WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
_EN_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_ISO_UTC = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z\b")
_CITE = re.compile(r"\[(\d+)\]")


def norm(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt, để so khớp không phụ thuộc dấu."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def get_tz(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return dt_timezone.utc


def now_in(tz_name: str) -> datetime:
    return datetime.now(get_tz(tz_name))


def now_line(tz_name: str, lang: str) -> str:
    now = now_in(tz_name)
    if lang == "vi":
        return (
            f"Thời điểm hiện tại: {_VI_WEEKDAYS[now.weekday()]}, {now:%d/%m/%Y %H:%M} (múi giờ {tz_name}). "
            'Mọi mốc thời gian như "hôm nay", "hôm qua", "tuần này", "mới nhất" phải được hiểu theo thời điểm này.'
        )
    return (
        f"Current time: {_EN_WEEKDAYS[now.weekday()]}, {now:%Y-%m-%d %H:%M} (timezone {tz_name}). "
        'Interpret any time reference such as "today", "yesterday", "this week" or "latest" relative to this moment.'
    )


def format_dt(dt: datetime, tz_name: str, lang: str) -> str:
    local = dt.astimezone(get_tz(tz_name))
    return f"{local:%d/%m/%Y lúc %H:%M}" if lang == "vi" else f"{local:%Y-%m-%d %H:%M}"


def format_ms(ms: int, tz_name: str, lang: str) -> str:
    return format_dt(datetime.fromtimestamp(ms / 1000, dt_timezone.utc), tz_name, lang)


def localize_dates(text: str, tz_name: str, lang: str) -> str:
    """Đổi ngày giờ dạng ISO (UTC) trong văn bản sang giờ địa phương, dễ đọc hơn."""

    def repl(m: re.Match[str]) -> str:
        try:
            dt = datetime(*(int(g) for g in m.groups()), tzinfo=dt_timezone.utc)
        except ValueError:
            return m.group(0)
        return format_dt(dt, tz_name, lang)

    return _ISO_UTC.sub(repl, text)


def clean_answer(text: str, valid_indexes: set[int]) -> str:
    """Xóa [n] không tương ứng nguồn nào và các dòng lặp lại."""
    removed = False

    def fix(m: re.Match[str]) -> str:
        nonlocal removed
        if int(m.group(1)) in valid_indexes:
            return m.group(0)
        removed = True
        return ""

    text = _CITE.sub(fix, text)
    if removed:
        text = re.sub(r" +([.,;:!?])", r"\1", text)
    seen: set[str] = set()
    out: list[str] = []
    for line in text.split("\n"):
        key = norm(_CITE.sub("", line)).strip()
        if len(key) >= 15:
            if key in seen:
                continue
            seen.add(key)
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()