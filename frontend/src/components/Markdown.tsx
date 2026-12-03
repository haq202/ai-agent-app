import { useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

interface Props {
  text: string;
  validIndexes: Set<number>;
  onCite: (index: number) => void;
}

/** Biến [n] (n là nguồn hợp lệ) thành liên kết nội bộ #cite-n để thay bằng nút bấm. */
function linkCitations(text: string, valid: Set<number>): string {
  return text.replace(/\[(\d+)\](?!\()/g, (match, n: string) =>
    valid.has(Number(n)) ? `[\\[${n}\\]](#cite-${n})` : match,
  );
}

function buildComponents(onCite: (index: number) => void): Components {
  return {
    p: ({ children }) => <p className="my-1.5">{children}</p>,
    h1: ({ children }) => <h1 className="mb-1 mt-3 text-base font-semibold">{children}</h1>,
    h2: ({ children }) => <h2 className="mb-1 mt-3 text-base font-semibold">{children}</h2>,
    h3: ({ children }) => <h3 className="mb-1 mt-2 text-sm font-semibold">{children}</h3>,
    ul: ({ children }) => <ul className="my-1.5 list-disc pl-5">{children}</ul>,
    ol: ({ children }) => <ol className="my-1.5 list-decimal pl-5">{children}</ol>,
    li: ({ children }) => <li className="my-0.5">{children}</li>,
    blockquote: ({ children }) => (
      <blockquote className="my-2 border-l-4 border-slate-300 pl-3 text-slate-600">{children}</blockquote>
    ),
    hr: () => <hr className="my-3 border-slate-200" />,
    pre: ({ children }) => (
      <pre className="my-2 overflow-x-auto rounded bg-slate-100 p-3 text-xs">{children}</pre>
    ),
    code: ({ children }) => (
      <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.85em]">{children}</code>
    ),
    table: ({ children }) => (
      <div className="my-2 overflow-x-auto">
        <table className="min-w-full border-collapse text-xs">{children}</table>
      </div>
    ),
    th: ({ children }) => (
      <th className="border border-slate-300 bg-slate-50 px-2 py-1 text-left font-semibold">{children}</th>
    ),
    td: ({ children }) => <td className="border border-slate-300 px-2 py-1">{children}</td>,
    a: ({ href, children }) => {
      const cite = href ? /^#cite-(\d+)$/.exec(href) : null;
      if (cite) {
        return (
          <button
            type="button"
            onClick={() => onCite(Number(cite[1]))}
            className="mx-0.5 rounded bg-indigo-100 px-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-200"
          >
            {children}
          </button>
        );
      }
      return (
        <a href={href} target="_blank" rel="noopener noreferrer" className="text-indigo-600 underline">
          {children}
        </a>
      );
    },
  };
}

export function Markdown({ text, validIndexes, onCite }: Props) {
  const components = useMemo(() => buildComponents(onCite), [onCite]);
  const source = useMemo(() => linkCitations(text, validIndexes), [text, validIndexes]);
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
      {source}
    </ReactMarkdown>
  );
}