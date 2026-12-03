import { useState } from "react";
import type { ChatMessage } from "../lib/types";
import { SourceList } from "./SourceList";

function CitedText({
  text,
  validIndexes,
  onCite,
}: {
  text: string;
  validIndexes: Set<number>;
  onCite: (index: number) => void;
}) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <>
      {parts.map((part, i) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (match && validIndexes.has(Number(match[1]))) {
          const index = Number(match[1]);
          return (
            <button
              key={i}
              type="button"
              onClick={() => onCite(index)}
              className="mx-0.5 rounded bg-indigo-100 px-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-200"
            >
              {part}
            </button>
          );
        }
        return <span key={i}>{part}</span>;
      })}
    </>
  );
}

export function MessageBubble({ message }: { message: ChatMessage }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);

  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2 text-sm text-white">
          {message.content}
        </div>
      </div>
    );
  }

  const sources = message.sources ?? [];
  const validIndexes = new Set(sources.map((s) => s.index));
  const toggle = (index: number) => setOpenIndex((cur) => (cur === index ? null : index));

  return (
    <div className="flex justify-start">
      <div
        className={`max-w-[85%] rounded-2xl rounded-bl-sm border px-4 py-2 text-sm ${
          message.error ? "border-red-200 bg-red-50 text-red-700" : "border-slate-200 bg-white text-slate-800"
        }`}
      >
        <div className="whitespace-pre-wrap break-words">
          {message.content === "" && message.streaming ? (
            <span className="text-slate-400">Đang suy nghĩ…</span>
          ) : (
            <CitedText text={message.content} validIndexes={validIndexes} onCite={toggle} />
          )}
          {message.streaming && message.content !== "" && <span className="animate-pulse">▍</span>}
        </div>
        {message.usedFallback && (
          <div className="mt-2 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">
            Không tìm thấy trong tài liệu
          </div>
        )}
        {sources.length > 0 && <SourceList sources={sources} openIndex={openIndex} onToggle={toggle} />}
      </div>
    </div>
  );
}