import type { Conversation } from "../lib/types";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  disabled: boolean;
  open: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (c: Conversation) => void;
  onDelete: (c: Conversation) => void;
  onClose: () => void;
}

export function ConversationSidebar({
  conversations,
  activeId,
  disabled,
  open,
  onSelect,
  onNew,
  onRename,
  onDelete,
  onClose,
}: Props) {
  return (
    <>
      {open && <div className="fixed inset-0 z-10 bg-black/30 md:hidden" onClick={onClose} />}
      <aside
        className={`${open ? "flex" : "hidden"} absolute inset-y-0 left-0 z-20 w-64 flex-col border-r border-slate-200 bg-white md:static md:flex`}
      >
        <div className="p-2">
          <button
            type="button"
            onClick={onNew}
            disabled={disabled}
            className="w-full rounded-md border border-indigo-200 bg-indigo-50 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
          >
            + Cuộc trò chuyện mới
          </button>
        </div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-2">
          {conversations.length === 0 && (
            <li className="px-2 py-4 text-center text-xs text-slate-400">Chưa có cuộc trò chuyện nào</li>
          )}
          {conversations.map((c) => (
            <li
              key={c.id}
              className={`flex items-center gap-1 rounded-md pr-1 ${
                c.id === activeId ? "bg-indigo-50" : "hover:bg-slate-100"
              }`}
            >
              <button
                type="button"
                onClick={() => onSelect(c.id)}
                disabled={disabled}
                title={c.title}
                className="min-w-0 flex-1 truncate px-2 py-2 text-left text-sm text-slate-700 disabled:opacity-60"
              >
                {c.title}
              </button>
              <button
                type="button"
                onClick={() => onRename(c)}
                disabled={disabled}
                title="Đổi tên"
                className="px-1 text-xs text-slate-400 hover:text-indigo-600 disabled:opacity-40"
              >
                ✎
              </button>
              <button
                type="button"
                onClick={() => onDelete(c)}
                disabled={disabled}
                title="Xóa"
                className="px-1 text-xs text-slate-400 hover:text-red-600 disabled:opacity-40"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      </aside>
    </>
  );
}