import { useMemo, useState } from "react";
import type { ChatMessage } from "../lib/types";
import { Markdown } from "./Markdown";
import { SourceList } from "./SourceList";

interface Props {
  message: ChatMessage;
  canEdit?: boolean;
  onEdit?: (message: ChatMessage, newText: string) => void;
}

export function MessageBubble({ message, canEdit = false, onEdit }: Props) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const sources = message.sources;
  const validIndexes = useMemo(() => new Set((sources ?? []).map((s) => s.index)), [sources]);

  if (message.role === "user") {
    if (editing) {
      const unchanged = draft.trim() === "" || draft.trim() === message.content;
      return (
        <div className="flex justify-end">
          <div className="w-full max-w-[85%] space-y-2 rounded-2xl border border-indigo-300 bg-white p-3">
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={3}
              maxLength={2000}
              autoFocus
              className="w-full resize-none rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditing(false)}
                className="rounded-md px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100"
              >
                Hủy
              </button>
              <button
                type="button"
                disabled={unchanged}
                onClick={() => {
                  setEditing(false);
                  onEdit?.(message, draft.trim());
                }}
                className="rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                Gửi lại
              </button>
            </div>
          </div>
        </div>
      );
    }
    return (
      <div className="group flex items-end justify-end gap-1">
        {canEdit && onEdit && (
          <button
            type="button"
            title="Sửa câu hỏi"
            onClick={() => {
              setDraft(message.content);
              setEditing(true);
            }}
            className="px-1 text-xs text-slate-400 opacity-100 hover:text-indigo-600 focus:opacity-100 sm:opacity-0 sm:group-hover:opacity-100"
          >
            ✎
          </button>
        )}
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2 text-sm text-white">
          {message.content}
        </div>
      </div>
    );
  }

  const toggle = (index: number) => setOpenIndex((cur) => (cur === index ? null : index));

  return (
    <div className="flex justify-start">
      <div
        className={`max-w-[85%] rounded-2xl rounded-bl-sm border px-4 py-2 text-sm ${
          message.error ? "border-red-200 bg-red-50 text-red-700" : "border-slate-200 bg-white text-slate-800"
        }`}
      >
        <div className="break-words">
          {message.content === "" && message.streaming ? (
            <span className="text-slate-400">{message.status ?? "Đang suy nghĩ…"}</span>
          ) : (
            <Markdown text={message.content} validIndexes={validIndexes} onCite={toggle} />
          )}
          {message.streaming && message.content !== "" && <span className="animate-pulse">▍</span>}
        </div>
        {message.usedFallback && (
          <div className="mt-2 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">
            Không tìm thấy trong tài liệu
          </div>
        )}
        {sources && sources.length > 0 && (
          <SourceList sources={sources} openIndex={openIndex} onToggle={toggle} />
        )}
      </div>
    </div>
  );
}