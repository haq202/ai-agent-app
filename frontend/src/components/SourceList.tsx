import type { Source } from "../lib/types";

interface Props {
  sources: Source[];
  openIndex: number | null;
  onToggle: (index: number) => void;
}

export function SourceList({ sources, openIndex, onToggle }: Props) {
  return (
    <div className="mt-3 border-t border-slate-200 pt-2">
      <div className="mb-1 text-xs font-medium text-slate-500">
        Nguồn ({sources.length})
      </div>
      <ul className="space-y-1">
        {sources.map((s) => {
          const open = openIndex === s.index;
          const safeUrl = s.url && s.url.startsWith("https://") ? s.url : null;
          return (
            <li
              key={s.index}
              className="rounded-md border border-slate-200 bg-slate-50"
            >
              <button
                type="button"
                onClick={() => onToggle(s.index)}
                className="flex w-full items-center gap-2 px-2 py-1 text-left text-xs"
              >
                <span className="font-semibold text-indigo-600">
                  [{s.index}]
                </span>
                <span className="truncate text-slate-700">{s.filename}</span>
                {s.location && (
                  <span className="shrink-0 truncate text-slate-400">
                    · {s.location}
                  </span>
                )}
                {s.score > 0 && (
                  <span className="ml-auto shrink-0 text-slate-400">
                    {s.score.toFixed(2)}
                  </span>
                )}
              </button>
              {open && (
                <div className="border-t border-slate-200 px-2 py-1">
                  <p className="whitespace-pre-wrap break-words text-xs text-slate-600">
                    {s.snippet}
                  </p>
                  {safeUrl && (
                    <a
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-1 inline-block text-xs text-indigo-600 underline"
                    >
                      Mở trong Gmail
                    </a>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
