import type { Source } from "../lib/types";

interface Props {
  sources: Source[];
  openIndex: number | null;
  onToggle: (index: number) => void;
}

export function SourceList({ sources, openIndex, onToggle }: Props) {
  return (
    <div className="mt-3 border-t border-slate-200 pt-2">
      <div className="mb-1 text-xs font-medium text-slate-500">Nguồn ({sources.length})</div>
      <ul className="space-y-1">
        {sources.map((s) => {
          const open = openIndex === s.index;
          return (
            <li key={s.index} className="rounded-md border border-slate-200 bg-slate-50">
              <button
                type="button"
                onClick={() => onToggle(s.index)}
                className="flex w-full items-center gap-2 px-2 py-1 text-left text-xs"
              >
                <span className="font-semibold text-indigo-600">[{s.index}]</span>
                <span className="truncate text-slate-700">{s.filename}</span>
                {s.location && <span className="shrink-0 text-slate-400">· {s.location}</span>}
                <span className="ml-auto shrink-0 text-slate-400">{s.score.toFixed(2)}</span>
              </button>
              {open && (
                <p className="whitespace-pre-wrap break-words border-t border-slate-200 px-2 py-1 text-xs text-slate-600">
                  {s.snippet}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}