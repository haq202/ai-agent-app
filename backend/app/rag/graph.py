import logging
import re
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.core.domain import DomainConfig
from app.ingest.embeddings import Embedder
from app.rag.llm_client import LLMClient
from app.rag.vectorstore import VectorStore

logger = logging.getLogger(__name__)

_VI_CHARS = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]",
    re.IGNORECASE,
)


def detect_lang(text: str) -> str:
    return "vi" if _VI_CHARS.search(text) else "en"


class RAGState(TypedDict, total=False):
    query: str
    user_role: str
    history: list[dict[str, str]]
    lang: str
    route: str            # "direct" | "rag"
    docs: list[dict[str, Any]]
    relevant: list[dict[str, Any]]
    answer: str
    used_fallback: bool


class RAGService:
    """Graph: route -> (direct | retrieve -> grade -> (generate | fallback)) -> answer."""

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

    # ---------- nodes ----------
    async def route_node(self, state: RAGState) -> dict[str, Any]:
        lang = detect_lang(state["query"])
        is_smalltalk = bool(self._greeting and self._greeting.match(state["query"]))
        return {"lang": lang, "route": "direct" if is_smalltalk else "rag"}

    async def retrieve_node(self, state: RAGState) -> dict[str, Any]:
        vectors = await self.embedder.aembed([state["query"]])
        docs = await self.store.search(vectors[0], state["user_role"], self.domain.top_k)
        logger.info("retrieve: %d docs (role=%s)", len(docs), state["user_role"])
        return {"docs": docs}

    async def grade_node(self, state: RAGState) -> dict[str, Any]:
        relevant = [d for d in state.get("docs", []) if d["score"] >= self.domain.min_score]
        writer = get_stream_writer()
        writer(
            {
                "type": "sources",
                "sources": [
                    {
                        "index": i + 1,
                        "doc_id": d["doc_id"],
                        "filename": d["filename"],
                        "location": d.get("location", ""),
                        "chunk_index": d.get("chunk_index"),
                        "score": round(float(d["score"]), 4),
                        "snippet": d["text"][:300],
                        "url": d.get("url"),
                    }
                    for i, d in enumerate(relevant)
                ],
            }
        )
        return {"relevant": relevant}

    def _build_messages(self, state: RAGState) -> list[dict[str, str]]:
        lang = state.get("lang", "en")
        history = state.get("history", [])
        relevant = state.get("relevant", [])
        if state.get("route") == "direct" or not relevant:
            system = self.domain.pick(self.domain.direct_prompt, lang)
            user_content = state["query"]
        else:
            system = self.domain.pick(self.domain.system_prompt, lang)
            blocks: list[str] = []
            used = 0
            for i, d in enumerate(relevant, start=1):
                loc = f" ({d['location']})" if d.get("location") else ""
                block = f"[{i}] {d['filename']}{loc}\n{d['text']}"
                if used + len(block) > self.domain.max_context_chars and blocks:
                    break
                blocks.append(block)
                used += len(block)
            label = "Ngữ cảnh" if lang == "vi" else "Context"
            q_label = "Câu hỏi" if lang == "vi" else "Question"
            user_content = f"{label}:\n" + "\n\n".join(blocks) + f"\n\n{q_label}: {state['query']}"
        return [{"role": "system", "content": system}, *history, {"role": "user", "content": user_content}]

    async def generate_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        messages = self._build_messages(state)
        parts: list[str] = []
        async for token in self.llm.stream(
            messages, self.domain.temperature, self.domain.max_tokens
        ):
            parts.append(token)
            writer({"type": "token", "content": token})
        return {"answer": "".join(parts), "used_fallback": False}

    async def fallback_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        text = self.domain.pick(self.domain.fallback_message, state.get("lang", "en"))
        writer({"type": "token", "content": text})
        return {"answer": text, "used_fallback": True}

    async def answer_node(self, state: RAGState) -> dict[str, Any]:
        writer = get_stream_writer()
        writer({"type": "done", "used_fallback": bool(state.get("used_fallback"))})
        return {}

    # ---------- edges ----------
    @staticmethod
    def _after_route(state: RAGState) -> str:
        return "generate" if state["route"] == "direct" else "retrieve"

    @staticmethod
    def _after_grade(state: RAGState) -> str:
        return "generate" if state.get("relevant") else "fallback"

    def _build(self):
        g = StateGraph(RAGState)
        g.add_node("route", self.route_node)
        g.add_node("retrieve", self.retrieve_node)
        g.add_node("grade", self.grade_node)
        g.add_node("generate", self.generate_node)
        g.add_node("fallback", self.fallback_node)
        g.add_node("answer", self.answer_node)

        g.add_edge(START, "route")
        g.add_conditional_edges("route", self._after_route, {"generate": "generate", "retrieve": "retrieve"})
        g.add_edge("retrieve", "grade")
        g.add_conditional_edges("grade", self._after_grade, {"generate": "generate", "fallback": "fallback"})
        g.add_edge("generate", "answer")
        g.add_edge("fallback", "answer")
        g.add_edge("answer", END)
        return g.compile()