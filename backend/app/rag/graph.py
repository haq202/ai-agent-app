import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.core.domain import DomainConfig
from app.ingest.embeddings import Embedder
from app.rag import prompts
from app.rag.llm_client import LLMClient
from app.rag.stats import format_stats
from app.rag.textutil import clean_answer, localize_dates, norm, now_in, now_line
from app.rag.timeparse import TimeScope, parse_time_scope
from app.rag.vectorstore import VectorStore

logger = logging.getLogger(__name__)

_VI_CHARS = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)
_CITE = re.compile(r"\[(\d+)\]")
_WORD = re.compile(r"[^\W_]+")
INTENTS = ("docs", "chitchat", "general", "decline")
DEFAULT_LATEST = 3
LATEST_SNIPPET_CHARS = 400

_STATS_COUNT = re.compile(r"\b(bao nhieu|so luong|how many|number of|tong so)\b")
_STATS_OBJECT = re.compile(
    r"\b(mail|mails|email|emails|thu dien tu|thread|tai lieu|tep|file|files|document|documents)\b"
)
_STATS_SYNC = re.compile(r"\b(da dong bo|dang dong bo|dong bo duoc|dong bo xong|synced|sync status)\b")
_NOT_ENTITY = {"gmail", "google"}

StatsProvider = Callable[[str], Awaitable[dict[str, Any]]]


def detect_lang(text: str) -> str:
    return "vi" if _VI_CHARS.search(text) else "en"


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
            anchors.add(norm(tok))
        elif has_digit and len(tok) >= 4:
            anchors.add(tok)
        elif i > 0 and tok[0].isupper():
            anchors.add(norm(tok))
    return anchors


def is_stats_query(query: str) -> bool:
    """Câu hỏi đếm hoặc hỏi tình trạng đồng bộ ("bao nhiêu mail", "đã đồng bộ"), không nhắc tên riêng cụ thể."""
    if anchor_terms(query) - _NOT_ENTITY:
        return False
    q = norm(query)
    return bool((_STATS_COUNT.search(q) and _STATS_OBJECT.search(q)) or _STATS_SYNC.search(q))


def dedupe(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bỏ các đoạn có nội dung giống hệt nhau (giữ đoạn điểm cao nhất, vì docs đã sắp theo điểm giảm dần)."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for d in docs:
        key = norm(str(d["text"]))[:500]
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out


class RAGState(TypedDict, total=False):
    query: str
    user_role: str
    history: list[dict[str, str]]
    lang: str
    intent: str            # docs | chitchat | general | decline | stats
    standalone: str        # câu hỏi đã viết lại cho đủ ý
    scope: Any             # TimeScope
    latest_mode: bool      # True: danh sách thư mới nhất theo thời gian, không tìm theo nghĩa
    docs: list[dict[str, Any]]
    relevant: list[dict[str, Any]]
    mode: str              # rag | direct
    answer: str
    used_fallback: bool


class RAGService:
    """analyze -> (retrieve -> grade -> generate | fallback) | direct | decline | stats -> answer."""

    def __init__(
        self,
        domain: DomainConfig,
        embedder: Embedder,
        store: VectorStore,
        llm: LLMClient,
        stats_provider: StatsProvider | None = None,
    ) -> None:
        self.domain = domain
        self.embedder = embedder
        self.store = store
        self.llm = llm
        self.stats_provider = stats_provider
        patterns = "|".join(re.escape(p) for p in domain.greeting_patterns)
        self._greeting = (
            re.compile(rf"^\s*({patterns})[\s!.,?]*$", re.IGNORECASE) if patterns else None
        )
        self.graph = self._build()

    # ---------- tiện ích ----------
    async def _stream_llm(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        """Stream câu trả lời, tự dừng khi model rơi vào vòng lặp."""
        writer = get_stream_writer()
        text = ""
        seen: set[str] = set()
        checked = 0
        agen = self.llm.stream(messages, self.domain.temperature, max_tokens)
        try:
            async for token in agen:
                text += token
                writer({"type": "token", "content": token})
                finished = text.split("\n")[:-1]
                looped = False
                for line in finished[checked:]:
                    key = norm(_CITE.sub("", line)).strip()
                    if len(key) >= 25:
                        if key in seen:
                            looped = True
                            break
                        seen.add(key)
                checked = len(finished)
                if not looped and len(text) > 240:
                    looped = text.count(text[-80:]) >= 3  # cùng một đoạn lặp lại liên tục trên một dòng
                if looped:
                    logger.warning("Phát hiện vòng lặp khi sinh câu trả lời, dừng sớm")
                    break
        finally:
            await agen.aclose()
        return text

    def _source_dict(self, d: dict[str, Any], lang: str) -> dict[str, Any]:
        return {
            "index": d["index"],
            "doc_id": d["doc_id"],
            "filename": d["filename"],
            "location": localize_dates(d.get("location", ""), self.domain.timezone, lang),
            "chunk_index": d.get("chunk_index"),
            "score": round(float(d["score"]), 4),
            "snippet": localize_dates(d["text"][:300], self.domain.timezone, lang),
            "url": d.get("url"),
        }

    # ---------- nodes ----------
    async def analyze_node(self, state: RAGState) -> dict[str, Any]:
        query = state["query"]
        history = state.get("history", [])
        lang = detect_lang(query)
        if self._greeting and self._greeting.match(query):
            return {"lang": lang, "intent": "chitchat", "standalone": query, "scope": TimeScope()}
        if is_stats_query(query):
            return {"lang": lang, "intent": "stats", "standalone": query, "scope": TimeScope()}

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
        scope = parse_time_scope(standalone, now_in(self.domain.timezone))
        logger.info(
            "analyze: intent=%s, viết lại=%s, latest=%s, khoảng thời gian=%s",
            intent, standalone != query, scope.latest, scope.label or "-",
        )
        return {"lang": lang, "intent": intent, "standalone": standalone, "scope": scope}

    async def retrieve_node(self, state: RAGState) -> dict[str, Any]:
        get_stream_writer()({"type": "status", "text": "Đang tìm trong tài liệu…"})
        scope: TimeScope = state.get("scope") or TimeScope()
        question, role = state["standalone"], state["user_role"]

        if scope.latest and not anchor_terms(question):
            docs = await self.store.latest(role, scope.count or DEFAULT_LATEST, scope.after_ms, scope.before_ms)
            if not docs:
                logger.info("latest: không có dữ liệu thời gian (cần Đồng bộ lại toàn bộ?)")
            return {"docs": docs, "latest_mode": True}

        vectors = await self.embedder.aembed([question])
        found = await self.store.search(vectors[0], role, self.domain.top_k, scope.after_ms, scope.before_ms)
        docs = dedupe([d for d in found if d["score"] >= self.domain.min_score_floor])
        logger.info("retrieve: %d ứng viên sau lọc (role=%s)", len(docs), role)
        return {"docs": docs, "latest_mode": False}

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
            haystack = norm(f"{d['filename']} {d.get('location', '')} {d['text']}")
            if d["score"] >= self.domain.strong_score or any(a in haystack for a in anchors):
                kept.append(d)
        if len(kept) < len(picked):
            logger.info("entity guard: loại %d đoạn không chứa tên riêng của câu hỏi", len(picked) - len(kept))
        return kept

    async def _select(self, question: str, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._entity_guard(question, await self._pick(question, docs))

    async def grade_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        scope: TimeScope = state.get("scope") or TimeScope()
        docs = state.get("docs", [])
        selected: list[dict[str, Any]] = []
        if state.get("latest_mode"):
            # Danh sách đã được vector DB sắp theo thời gian; chỉ cần rút gọn nội dung
            selected = [dict(d, text=str(d["text"])[:LATEST_SNIPPET_CHARS]) for d in docs]
        elif docs:
            writer({"type": "status", "text": "Đang chọn thông tin phù hợp…"})
            selected = await self._select(state["standalone"], docs)
            if scope.latest:
                selected.sort(key=lambda d: d.get("date_ms") or 0, reverse=True)
        for i, d in enumerate(selected, start=1):
            d["index"] = i

        def is_selected(d: dict[str, Any]) -> bool:
            return any(
                d.get("doc_id") == s.get("doc_id") and d.get("chunk_index") == s.get("chunk_index")
                for s in selected
            )

        writer(
            {
                "type": "retrieval",  # dùng để gỡ lỗi và kiểm thử, giao diện bỏ qua
                "mode": "latest" if state.get("latest_mode") else "semantic",
                "scope": scope.label,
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
                        "picked": is_selected(d),
                    }
                    for rank, d in enumerate(docs, start=1)
                ],
            }
        )
        return {"relevant": selected}

    def _rag_messages(self, state: RAGState) -> list[dict[str, str]]:
        lang = state.get("lang", "en")
        scope: TimeScope = state.get("scope") or TimeScope()
        tz = self.domain.timezone
        blocks: list[str] = []
        used = 0
        for d in state["relevant"]:
            loc = f" ({d['location']})" if d.get("location") else ""
            block = localize_dates(f"[{d['index']}] {d['filename']}{loc}\n{d['text']}", tz, lang)
            if used + len(block) > self.domain.max_context_chars and blocks:
                break
            blocks.append(block)
            used += len(block)

        if lang == "vi":
            label, q_label, full_label = "Ngữ cảnh", "Câu hỏi", "Câu hỏi đầy đủ ý"
            reminder = "Lưu ý: ghi số nguồn [n] ngay sau mỗi thông tin lấy từ ngữ cảnh, và trả lời đúng điều được hỏi."
            ordered = "Các đoạn trên đã được sắp xếp từ mới nhất đến cũ nhất. Hãy trình bày theo đúng thứ tự đó."
            range_note = "Phạm vi thời gian đã áp dụng"
        else:
            label, q_label, full_label = "Context", "Question", "Full question"
            reminder = "Reminder: put the source number [n] right after each statement taken from the context, and answer exactly what was asked."
            ordered = "The passages above are sorted from newest to oldest. Present them in that order."
            range_note = "Time range applied"

        user = f"{label}:\n" + "\n\n".join(blocks)
        if scope.latest or state.get("latest_mode"):
            user += f"\n\n{ordered}"
        user += f"\n\n{q_label}: {state['query']}"
        if state.get("standalone") and state["standalone"] != state["query"]:
            user += f"\n({full_label}: {state['standalone']})"
        if scope.label:
            user += f"\n({range_note}: {scope.label})"
        user += f"\n\n{reminder}"

        system = self.domain.pick(self.domain.system_prompt, lang) + "\n" + now_line(tz, lang)
        return [
            {"role": "system", "content": system},
            *state.get("history", []),
            {"role": "user", "content": user},
        ]

    async def generate_node(self, state: RAGState) -> dict[str, Any]:
        answer = await self._stream_llm(self._rag_messages(state), self.domain.max_tokens)
        return {"answer": answer, "mode": "rag", "used_fallback": False}

    async def direct_node(self, state: RAGState) -> dict[str, Any]:
        lang = state.get("lang", "en")
        system = self.domain.pick(self.domain.direct_prompt, lang) + "\n" + now_line(self.domain.timezone, lang)
        messages = [
            {"role": "system", "content": system},
            *state.get("history", []),
            {"role": "user", "content": state["query"]},
        ]
        answer = await self._stream_llm(messages, self.domain.general_max_tokens)
        return {"answer": answer, "mode": "direct", "used_fallback": False}

    async def stats_node(self, state: RAGState) -> dict[str, Any]:
        lang = state.get("lang", "en")
        if self.stats_provider is None:
            text = self.domain.pick(self.domain.fallback_message, lang)
        else:
            stats = await self.stats_provider(state["user_role"])
            text = format_stats(stats, lang, self.domain.timezone)
        get_stream_writer()({"type": "token", "content": text})
        return {"answer": text, "mode": "direct", "used_fallback": False}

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
        lang = state.get("lang", "en")
        raw = state.get("answer", "")
        relevant = state.get("relevant", []) if state.get("mode") == "rag" else []

        cleaned = clean_answer(raw, {d["index"] for d in relevant})
        if cleaned and cleaned != raw.strip():
            writer({"type": "answer_fix", "content": cleaned})  # thay nội dung đã stream bằng bản đã dọn

        sources: list[dict[str, Any]] = []
        if relevant:
            cited = {int(n) for n in _CITE.findall(cleaned)}
            # Model quên ghi số nguồn thì hiện các đoạn đã được chọn (đều đã qua lọc liên quan)
            chosen = [d for d in relevant if d["index"] in cited] or relevant
            sources = [self._source_dict(d, lang) for d in chosen]
        writer({"type": "sources", "sources": sources})
        writer({"type": "done", "used_fallback": bool(state.get("used_fallback"))})
        return {}

    # ---------- edges ----------
    @staticmethod
    def _after_analyze(state: RAGState) -> str:
        intent = state.get("intent", "docs")
        if intent in ("decline", "stats"):
            return intent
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
        g.add_node("stats", self.stats_node)
        g.add_node("decline", self.decline_node)
        g.add_node("fallback", self.fallback_node)
        g.add_node("answer", self.answer_node)

        g.add_edge(START, "analyze")
        g.add_conditional_edges(
            "analyze",
            self._after_analyze,
            {"retrieve": "retrieve", "direct": "direct", "decline": "decline", "stats": "stats"},
        )
        g.add_edge("retrieve", "grade")
        g.add_conditional_edges("grade", self._after_grade, {"generate": "generate", "fallback": "fallback"})
        for node in ("generate", "direct", "stats", "decline", "fallback"):
            g.add_edge(node, "answer")
        g.add_edge("answer", END)
        return g.compile()