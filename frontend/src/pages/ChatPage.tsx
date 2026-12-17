import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import * as api from "../lib/api";
import { useChatSocket } from "../hooks/useChatSocket";
import { ConversationSidebar } from "../components/ConversationSidebar";
import { MessageBubble } from "../components/MessageBubble";
import type {
  ChatEvent,
  ChatMessage,
  Conversation,
  MessageItem,
} from "../lib/types";

let idCounter = 0;
const newId = () => `m${Date.now().toString(36)}${(idCounter++).toString(36)}`;

const toChatMessages = (items: MessageItem[]): ChatMessage[] =>
  items.map((m, i) => ({
    id: `h${i}`,
    dbId: m.id,
    role: m.role,
    content: m.content,
    sources: m.sources ?? undefined,
  }));

const STATUS_LABEL = {
  ready: { text: "Đã kết nối", dot: "bg-emerald-500" },
  connecting: { text: "Đang kết nối…", dot: "bg-amber-500" },
  closed: { text: "Mất kết nối", dot: "bg-red-500" },
} as const;

export function ChatPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const assistantIdRef = useRef<string>(""); // id (phía giao diện) của câu trả lời đang stream
  const userIdRef = useRef<string>(""); // id (phía giao diện) của câu hỏi vừa gửi
  const bottomRef = useRef<HTMLDivElement>(null);

  const refreshConversations = useCallback(async () => {
    try {
      setConversations(await api.listConversations());
    } catch (e) {
      setNotice(api.errorText(e));
    }
  }, []);

  const handleEvent = useCallback(
    (event: ChatEvent) => {
      if (event.type === "conversation") {
        setActiveId(event.id);
        return;
      }
      if (event.type === "user_saved") {
        const userId = userIdRef.current;
        setMessages((prev) =>
          prev.map((m) => (m.id === userId ? { ...m, dbId: event.id } : m)),
        );
        return;
      }
      const assistantId = assistantIdRef.current;
      setMessages((prev) =>
        prev.map((m) => {
          if (m.id !== assistantId) return m;
          switch (event.type) {
            case "status":
              return m.content ? m : { ...m, status: event.text };
            case "sources":
              return { ...m, sources: event.sources };
            case "token":
              return {
                ...m,
                content: m.content + event.content,
                status: undefined,
              };
            case "assistant_saved":
              return { ...m, dbId: event.id };
            case "done":
              return {
                ...m,
                streaming: false,
                usedFallback: event.used_fallback,
                status: undefined,
              };
            case "error":
              return {
                ...m,
                streaming: false,
                error: true,
                status: undefined,
                content: m.content || event.message,
              };
            case "answer_fix":
              return { ...m, content: event.content };
            default:
              return m;
          }
        }),
      );
      if (event.type === "done" || event.type === "error") setStreaming(false);
      if (event.type === "done") void refreshConversations();
    },
    [refreshConversations],
  );

  const { status, send } = useChatSocket(handleEvent);

  // Tải danh sách hội thoại và mở hội thoại gần nhất
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await api.listConversations();
        if (cancelled) return;
        setConversations(list);
        if (list.length > 0) {
          const items = await api.getMessages(list[0].id);
          if (cancelled) return;
          setMessages((prev) =>
            prev.length > 0 ? prev : toChatMessages(items),
          );
          setActiveId((prev) => prev ?? list[0].id);
        }
      } catch (e) {
        if (!cancelled) setNotice(api.errorText(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Đang stream mà mất kết nối: đánh dấu lỗi
  useEffect(() => {
    if (status !== "ready" && streaming) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantIdRef.current
            ? {
                ...m,
                streaming: false,
                error: true,
                content: m.content || "Mất kết nối với máy chủ.",
              }
            : m,
        ),
      );
      setStreaming(false);
    }
  }, [status, streaming]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  /** Gửi một lượt hỏi. `base` là các tin nhắn được giữ lại phía trước. */
  const startTurn = (
    query: string,
    base: ChatMessage[],
    editMessageId: number | null,
  ): boolean => {
    const assistantId = newId();
    const userId = newId();
    assistantIdRef.current = assistantId;
    userIdRef.current = userId;
    if (!send(query, activeId, editMessageId)) {
      setNotice("Chưa kết nối tới máy chủ, vui lòng chờ giây lát rồi thử lại.");
      return false;
    }
    setNotice(null);
    setMessages([
      ...base,
      { id: userId, role: "user", content: query },
      { id: assistantId, role: "assistant", content: "", streaming: true },
    ]);
    setStreaming(true);
    return true;
  };

  const submit = () => {
    const query = input.trim();
    if (!query || streaming) return;
    if (startTurn(query, messages, null)) setInput("");
  };

  const editQuestion = (message: ChatMessage, newText: string) => {
    if (streaming || message.dbId === undefined) return;
    const index = messages.findIndex((m) => m.id === message.id);
    if (index === -1) return;
    const hasLater = index < messages.length - 1;
    if (
      hasLater &&
      !window.confirm(
        "Các tin nhắn phía sau câu hỏi này sẽ bị xóa và câu trả lời sẽ được tạo lại. Tiếp tục?",
      )
    ) {
      return;
    }
    startTurn(newText, messages.slice(0, index), message.dbId);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Bỏ qua Enter khi đang gõ dấu tiếng Việt (IME composition)
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  const newChat = () => {
    if (streaming) return;
    setActiveId(null);
    setMessages([]);
    setNotice(null);
    setSidebarOpen(false);
  };

  const selectConversation = async (id: string) => {
    if (streaming || id === activeId) {
      setSidebarOpen(false);
      return;
    }
    try {
      const items = await api.getMessages(id);
      setMessages(toChatMessages(items));
      setActiveId(id);
      setNotice(null);
      setSidebarOpen(false);
    } catch (e) {
      setNotice(api.errorText(e));
    }
  };

  const renameConversation = async (c: Conversation) => {
    const title = window
      .prompt("Tên mới cho cuộc trò chuyện:", c.title)
      ?.trim();
    if (!title || title === c.title) return;
    try {
      const updated = await api.renameConversation(c.id, title);
      setConversations((prev) =>
        prev.map((x) => (x.id === c.id ? updated : x)),
      );
    } catch (e) {
      setNotice(api.errorText(e));
    }
  };

  const deleteConversation = async (c: Conversation) => {
    if (!window.confirm(`Xóa cuộc trò chuyện "${c.title}"?`)) return;
    try {
      await api.deleteConversation(c.id);
      setConversations((prev) => prev.filter((x) => x.id !== c.id));
      if (c.id === activeId) {
        setActiveId(null);
        setMessages([]);
      }
    } catch (e) {
      setNotice(api.errorText(e));
    }
  };

  const st = STATUS_LABEL[status];

  return (
    <div className="relative flex h-full">
      <ConversationSidebar
        conversations={conversations}
        activeId={activeId}
        disabled={streaming}
        open={sidebarOpen}
        onSelect={(id) => void selectConversation(id)}
        onNew={newChat}
        onRename={(c) => void renameConversation(c)}
        onDelete={(c) => void deleteConversation(c)}
        onClose={() => setSidebarOpen(false)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-3 border-b border-slate-200 bg-white px-4 py-2 text-xs text-slate-500">
          <button
            type="button"
            onClick={() => setSidebarOpen(true)}
            className="rounded border border-slate-200 px-2 py-0.5 md:hidden"
          >
            ☰
          </button>
          <span className="flex items-center gap-2">
            <span className={`h-2 w-2 rounded-full ${st.dot}`} />
            {st.text}
          </span>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto bg-slate-50 p-4">
          {messages.length === 0 && (
            <p className="mt-10 text-center text-sm text-slate-400">
              Hãy đặt câu hỏi về các tài liệu bạn có quyền truy cập.
            </p>
          )}
          {messages.map((m) => (
            <MessageBubble
              key={m.id}
              message={m}
              canEdit={!streaming && m.role === "user" && m.dbId !== undefined}
              onEdit={editQuestion}
            />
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
    </div>
  );
}
