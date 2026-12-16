import logging
import re
import unicodedata
from typing import Any, TypedDict

from datetime import datetime, timezone as dt_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.core.domain import DomainConfig
from app.ingest.embeddings import Embedder
from app.rag import prompts
from app.rag.llm_client import LLMClient
from app.rag.vectorstore import VectorStore

logger = logging.getLogger(__name__)

_VI_CHARS = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)
_CITE = re.compile(r"\[(\d+)\]")
_WORD = re.compile(r"[^\W_]+")
INTENTS = ("docs", "chitchat", "general", "decline")


def detect_lang(text: str) -> str:
    return "vi" if _VI_CHARS.search(text) else "en"


def _norm(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt, để so khớp không phụ thuộc dấu."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def anchor_terms(question: str) -> set[str]:
    """Những từ buộc phải có mặt nếu đoạn thật sự nói về chủ thể của câu hỏi:
    tên riêng (viết hoa giữa câu), từ viết hoa toàn bộ (SOTATEK), mã có chữ số."""
    anchors: set[str] = set()
    for i, tok in enumerate(_WORD.findall(question)):
        if len(tok) < 3:
            continue
        has_digit = any(c.isdigit() for c in tok)
        has_alpha = any(c.isalpha() for c in tok)
        if (tok.isupper() and has_alpha) or (has_digit and has_alpha):
            anchors.add(_norm(tok))
        elif has_digit and len(tok) >= 4:
            anchors.add(tok)
        elif i > 0 and tok[0].isupper():
            anchors.add(_norm(tok))
    return anchors


def dedupe(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bỏ các đoạn có nội dung giống hệt nhau (giữ đoạn điểm cao nhất, vì docs đã sắp theo điểm giảm dần)."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for d in docs:
        key = _norm(str(d["text"]))[:500]
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out

_ISO_UTC = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z\b")


def localize_dates(text: str, tz_name: str, lang: str) -> str:
    """Đổi ngày giờ dạng ISO (UTC) trong ngữ cảnh sang giờ địa phương, dễ đọc hơn."""
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = dt_timezone.utc

    def repl(m: re.Match[str]) -> str:
        try:
            dt = datetime(*(int(g) for g in m.groups()), tzinfo=dt_timezone.utc).astimezone(tz)
        except ValueError:
            return m.group(0)
        return dt.strftime("%d/%m/%Y lúc %H:%M") if lang == "vi" else dt.strftime("%Y-%m-%d %H:%M")

    return _ISO_UTC.sub(repl, text)


class RAGState(TypedDict, total=False):
    query: str
    user_role: str
    history: list[dict[str, str]]
    lang: str
    intent: str            # docs | chitchat | general | decline
    standalone: str        # câu hỏi đã viết lại cho đủ ý
    docs: list[dict[str, Any]]
    relevant: list[dict[str, Any]]
    mode: str              # rag | direct
    answer: str
    used_fallback: bool


class RAGService:
    """analyze -> (retrieve -> grade -> generate | fallback) | direct | decline -> answer."""

    def __init__(
        self, domain: DomainConfig, embedder: Embedder, store: VectorStore, llm: LLMClient
    ) -> None:
        self.domain = domain
        self.embedder = embedder
        self.store = store
        self.llm = llm
        patterns = "|".join(re.escape(p) for p in domain.greeting_patterns)
        self._greeting = (
            re.compile(rf"^\s*({patterns})[\s!.,?]*$", re.IGNORECASE) if patterns else None
        )
        self.graph = self._build()

    # ---------- tiện ích ----------
    async def _stream_llm(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        writer = get_stream_writer()
        parts: list[str] = []
        async for token in self.llm.stream(messages, self.domain.temperature, max_tokens):
            parts.append(token)
            writer({"type": "token", "content": token})
        return "".join(parts)

    @staticmethod
    def _source_dict(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "index": d["index"],
            "doc_id": d["doc_id"],
            "filename": d["filename"],
            "location": d.get("location", ""),
            "chunk_index": d.get("chunk_index"),
            "score": round(float(d["score"]), 4),
            "snippet": d["text"][:300],
            "url": d.get("url"),
        }

    # ---------- nodes ----------
    async def analyze_node(self, state: RAGState) -> dict[str, Any]:
        query = state["query"]
        history = state.get("history", [])
        lang = detect_lang(query)
        if self._greeting and self._greeting.match(query):
            return {"lang": lang, "intent": "chitchat", "standalone": query}

        get_stream_writer()({"type": "status", "text": "Đang phân tích câu hỏi…"})
        intent, standalone = "docs", query
        try:
            raw = await self.llm.complete(
                prompts.analyze_messages(query, history), temperature=0.0, max_tokens=220
            )
            data = prompts.parse_json(raw)
            if data:
                if data.get("intent") in INTENTS:
                    intent = data["intent"]
                candidate = str(data.get("standalone") or "").strip()
                if history and candidate and len(candidate) <= 600:
                    standalone = candidate  # chỉ tin bản viết lại khi thật sự có lịch sử
                if data.get("lang") in ("vi", "en"):
                    lang = data["lang"]
        except Exception:  # noqa: BLE001
            logger.warning("Phân tích câu hỏi thất bại, dùng mặc định", exc_info=True)
        logger.info("analyze: intent=%s, viết lại=%s", intent, standalone != query)
        return {"lang": lang, "intent": intent, "standalone": standalone}

    async def retrieve_node(self, state: RAGState) -> dict[str, Any]:
        get_stream_writer()({"type": "status", "text": "Đang tìm trong tài liệu…"})
        vectors = await self.embedder.aembed([state["standalone"]])
        found = await self.store.search(vectors[0], state["user_role"], self.domain.top_k)
        docs = dedupe([d for d in found if d["score"] >= self.domain.min_score_floor])
        logger.info("retrieve: %d ứng viên sau lọc (role=%s)", len(docs), state["user_role"])
        return {"docs": docs}

    async def _llm_pick(self, question: str, docs: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        """Nhờ model chọn trong một nhóm nhỏ. Trả None nếu model lỗi hoặc xuất sai định dạng."""
        try:
            raw = await self.llm.complete(
                prompts.grade_messages(question, docs), temperature=0.0, max_tokens=60
            )
        except Exception:  # noqa: BLE001
            logger.warning("Chọn đoạn bằng LLM thất bại", exc_info=True)
            return None
        data = prompts.parse_json(raw)
        numbers = data.get("relevant") if data else None
        if not isinstance(numbers, list):
            return None
        picked: list[dict[str, Any]] = []
        seen: set[int] = set()
        for n in numbers:
            if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(docs) and n not in seen:
                seen.add(n)
                picked.append(docs[n - 1])
        return picked

    async def _pick(self, question: str, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Điểm số quyết định chính. Model chỉ xét các đoạn ở vùng mơ hồ để bổ sung vào chỗ còn trống."""
        limit = self.domain.max_selected
        strong = [d for d in docs if d["score"] >= self.domain.strong_score][:limit]
        ambiguous = [d for d in docs if self.domain.min_score <= d["score"] < self.domain.strong_score]
        picked = list(strong)
        room = limit - len(picked)
        if room > 0 and ambiguous:
            judged = await self._llm_pick(question, ambiguous[:4]) if self.domain.llm_grading else None
            extra = judged if judged is not None else ambiguous  # model lỗi hoặc tắt: nhận theo điểm
            picked += extra[:room]
        return picked

    def _entity_guard(self, question: str, picked: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Loại đoạn khớp yếu mà không chứa tên riêng nào của câu hỏi."""
        anchors = anchor_terms(question)
        if not anchors or not picked:
            return picked
        kept: list[dict[str, Any]] = []
        for d in picked:
            haystack = _norm(f"{d['filename']} {d.get('location', '')} {d['text']}")
            if d["score"] >= self.domain.strong_score or any(a in haystack for a in anchors):
                kept.append(d)
        if len(kept) < len(picked):
            logger.info("entity guard: loại %d đoạn không chứa tên riêng của câu hỏi", len(picked) - len(kept))
        return kept

    async def _select(self, question: str, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._entity_guard(question, await self._pick(question, docs))

    async def grade_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        docs = state.get("docs", [])
        selected: list[dict[str, Any]] = []
        if docs:
            writer({"type": "status", "text": "Đang chọn thông tin phù hợp…"})
            selected = await self._select(state["standalone"], docs)
        for i, d in enumerate(selected, start=1):
            d["index"] = i
        writer(
            {
                "type": "retrieval",  # dùng để gỡ lỗi và kiểm thử, giao diện bỏ qua
                "candidates": len(docs),
                "selected": [
                    {
                        "index": d["index"],
                        "doc_id": d["doc_id"],
                        "filename": d["filename"],
                        "location": d.get("location", ""),
                        "score": round(float(d["score"]), 4),
                    }
                    for d in selected
                ],
                "pool": [
                    {
                        "rank": rank,
                        "score": round(float(d["score"]), 3),
                        "doc": str(d["doc_id"])[:6],
                        "chunk": d.get("chunk_index"),
                        "title": str(d["filename"])[:40],
                        "picked": any(d is s for s in selected),
                    }
                    for rank, d in enumerate(docs, start=1)
                ],
            }
        )
        return {"relevant": selected}

    def _rag_messages(self, state: RAGState) -> list[dict[str, str]]:
        lang = state.get("lang", "en")
        blocks: list[str] = []
        used = 0
        for d in state["relevant"]:
            loc = f" ({d['location']})" if d.get("location") else ""
            block = localize_dates(
                f"[{d['index']}] {d['filename']}{loc}\n{d['text']}", self.domain.timezone, lang
            )
            if used + len(block) > self.domain.max_context_chars and blocks:
                break
            blocks.append(block)
            used += len(block)
        if lang == "vi":
            label, q_label, full_label = "Ngữ cảnh", "Câu hỏi", "Câu hỏi đầy đủ ý"
            reminder = "Lưu ý: ghi số nguồn [n] ngay sau mỗi thông tin lấy từ ngữ cảnh, và trả lời đúng điều được hỏi."
        else:
            label, q_label, full_label = "Context", "Question", "Full question"
            reminder = "Reminder: put the source number [n] right after each statement taken from the context, and answer exactly what was asked."
        user = f"{label}:\n" + "\n\n".join(blocks) + f"\n\n{q_label}: {state['query']}"
        if state.get("standalone") and state["standalone"] != state["query"]:
            user += f"\n({full_label}: {state['standalone']})"
        user += f"\n\n{reminder}"
        system = self.domain.pick(self.domain.system_prompt, lang)
        return [
            {"role": "system", "content": system},
            *state.get("history", []),
            {"role": "user", "content": user},
        ]

    async def generate_node(self, state: RAGState) -> dict[str, Any]:
        answer = await self._stream_llm(self._rag_messages(state), self.domain.max_tokens)
        return {"answer": answer, "mode": "rag", "used_fallback": False}

    async def direct_node(self, state: RAGState) -> dict[str, Any]:
        system = self.domain.pick(self.domain.direct_prompt, state.get("lang", "en"))
        messages = [
            {"role": "system", "content": system},
            *state.get("history", []),
            {"role": "user", "content": state["query"]},
        ]
        answer = await self._stream_llm(messages, self.domain.general_max_tokens)
        return {"answer": answer, "mode": "direct", "used_fallback": False}

    async def decline_node(self, state: RAGState) -> dict[str, Any]:
        text = self.domain.pick(self.domain.decline_message, state.get("lang", "en"))
        get_stream_writer()({"type": "token", "content": text})
        return {"answer": text, "mode": "direct", "used_fallback": False}

    async def fallback_node(self, state: RAGState) -> dict[str, Any]:
        text = self.domain.pick(self.domain.fallback_message, state.get("lang", "en"))
        get_stream_writer()({"type": "token", "content": text})
        return {"answer": text, "mode": "direct", "used_fallback": True}

    async def answer_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        sources: list[dict[str, Any]] = []
        if state.get("mode") == "rag":
            relevant = state.get("relevant", [])
            cited = {int(n) for n in _CITE.findall(state.get("answer", ""))}
            # Model quên ghi số nguồn thì hiện các đoạn đã được chọn (đều đã qua lọc liên quan)
            chosen = [d for d in relevant if d["index"] in cited] or relevant
            sources = [self._source_dict(d) for d in chosen]
        writer({"type": "sources", "sources": sources})
        writer({"type": "done", "used_fallback": bool(state.get("used_fallback"))})
        return {}

    # ---------- edges ----------
    @staticmethod
    def _after_analyze(state: RAGState) -> str:
        intent = state.get("intent", "docs")
        if intent == "decline":
            return "decline"
        return "retrieve" if intent == "docs" else "direct"

    @staticmethod
    def _after_grade(state: RAGState) -> str:
        return "generate" if state.get("relevant") else "fallback"

    def _build(self):
        g = StateGraph(RAGState)
        g.add_node("analyze", self.analyze_node)
        g.add_node("retrieve", self.retrieve_node)
        g.add_node("grade", self.grade_node)
        g.add_node("generate", self.generate_node)
        g.add_node("direct", self.direct_node)
        g.add_node("decline", self.decline_node)
        g.add_node("fallback", self.fallback_node)
        g.add_node("answer", self.answer_node)

        g.add_edge(START, "analyze")
        g.add_conditional_edges(
            "analyze",
            self._after_analyze,
            {"retrieve": "retrieve", "direct": "direct", "decline": "decline"},
        )
        g.add_edge("retrieve", "grade")
        g.add_conditional_edges("grade", self._after_grade, {"generate": "generate", "fallback": "fallback"})
        for node in ("generate", "direct", "decline", "fallback"):
            g.add_edge(node, "answer")
        g.add_edge("answer", END)
        return g.compile()