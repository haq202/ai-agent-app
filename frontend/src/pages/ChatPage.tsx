import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import * as api from "../lib/api";
import { useChatSocket } from "../hooks/useChatSocket";
import { MessageBubble } from "../components/MessageBubble";
import type { ChatEvent, ChatMessage } from "../lib/types";

let idCounter = 0;
const newId = () => `m${Date.now().toString(36)}${(idCounter++).toString(36)}`;

const STATUS_LABEL = {
  ready: { text: "Đã kết nối", dot: "bg-emerald-500" },
  connecting: { text: "Đang kết nối…", dot: "bg-amber-500" },
  closed: { text: "Mất kết nối", dot: "bg-red-500" },
} as const;

export function ChatPage() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const currentIdRef = useRef<string>("");
  const bottomRef = useRef<HTMLDivElement>(null);

  const handleEvent = useCallback((event: ChatEvent) => {
    const id = currentIdRef.current;
    setMessages((prev) =>
      prev.map((m) => {
        if (m.id !== id) return m;
        switch (event.type) {
          case "sources":
            return { ...m, sources: event.sources };
          case "token":
            return { ...m, content: m.content + event.content };
          case "done":
            return { ...m, streaming: false, usedFallback: event.used_fallback };
          case "error":
            return { ...m, streaming: false, error: true, content: m.content || event.message };
          default:
            return m;
        }
      }),
    );
    if (event.type === "done" || event.type === "error") setStreaming(false);
  }, []);

  const { status, send } = useChatSocket(handleEvent);

  // Tải lịch sử chat
  useEffect(() => {
    let cancelled = false;
    api
      .getHistory(50)
      .then((items) => {
        if (cancelled) return;
        const loaded: ChatMessage[] = items.map((h, i) => ({
          id: `h${i}`,
          role: h.role,
          content: h.content,
          sources: h.sources ?? undefined,
        }));
        setMessages((prev) => (prev.length > 0 ? prev : loaded));
      })
      .catch((e) => {
        if (!cancelled) setNotice(api.errorText(e));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Đang stream mà mất kết nối: đánh dấu lỗi
  useEffect(() => {
    if (status !== "ready" && streaming) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === currentIdRef.current
            ? { ...m, streaming: false, error: true, content: m.content || "Mất kết nối với máy chủ." }
            : m,
        ),
      );
      setStreaming(false);
    }
  }, [status, streaming]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const submit = () => {
    const query = input.trim();
    if (!query || streaming) return;
    const assistantId = newId();
    currentIdRef.current = assistantId;
    if (!send(query)) {
      setNotice("Chưa kết nối tới máy chủ, vui lòng chờ giây lát rồi thử lại.");
      return;
    }
    setNotice(null);
    setMessages((prev) => [
      ...prev,
      { id: newId(), role: "user", content: query },
      { id: assistantId, role: "assistant", content: "", streaming: true },
    ]);
    setInput("");
    setStreaming(true);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Bỏ qua Enter khi đang gõ dấu tiếng Việt (IME composition)
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  const clearHistory = async () => {
    if (!window.confirm("Xóa toàn bộ lịch sử chat của bạn?")) return;
    try {
      await api.clearHistory();
      setMessages([]);
    } catch (e) {
      setNotice(api.errorText(e));
    }
  };

  const st = STATUS_LABEL[status];

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2 text-xs text-slate-500">
        <span className="flex items-center gap-2">
          <span className={`h-2 w-2 rounded-full ${st.dot}`} />
          {st.text}
        </span>
        <button type="button" onClick={clearHistory} className="hover:text-red-600">
          Xóa lịch sử
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto bg-slate-50 p-4">
        {messages.length === 0 && (
          <p className="mt-10 text-center text-sm text-slate-400">
            Hãy đặt câu hỏi về các tài liệu bạn có quyền truy cập.
          </p>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} message={m} />
        ))}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-slate-200 bg-white p-3">
        {notice && <p className="mb-2 text-xs text-red-600">{notice}</p>}
        <div className="flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            rows={2}
            maxLength={2000}
            placeholder="Nhập câu hỏi… (Enter để gửi, Shift+Enter để xuống dòng)"
            className="flex-1 resize-none rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
          />
          <button
            type="button"
            onClick={submit}
            disabled={streaming || !input.trim() || status !== "ready"}
            className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            Gửi
          </button>
        </div>
      </div>
    </div>
  );
}