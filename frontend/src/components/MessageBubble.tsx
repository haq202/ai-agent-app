import { useMemo, useState } from "react";
import type { ChatMessage } from "../lib/types";
import { Markdown } from "./Markdown";
import { SourceList } from "./SourceList";

export function MessageBubble({ message }: { message: ChatMessage }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const sources = message.sources;
  const validIndexes = useMemo(() => new Set((sources ?? []).map((s) => s.index)), [sources]);

  if (message.role === "user") {
    return (
      <div className="flex justify-end">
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
            <span className="text-slate-400">Đang suy nghĩ…</span>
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