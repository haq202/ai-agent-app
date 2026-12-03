import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import * as api from "../lib/api";
import { useAuth } from "../auth/AuthContext";
import { ALL_ROLES, type DocumentItem, type Role } from "../lib/types";

const ACCEPT = ".pdf,.docx,.txt,.md,.html,.htm,.csv,.xlsx";

const STATUS_STYLE: Record<DocumentItem["status"], { label: string; cls: string }> = {
  processing: { label: "Đang xử lý", cls: "bg-amber-100 text-amber-800" },
  ready: { label: "Sẵn sàng", cls: "bg-emerald-100 text-emerald-800" },
  failed: { label: "Lỗi", cls: "bg-red-100 text-red-800" },
};

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function DocumentsPage() {
  const { user } = useAuth();
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [roles, setRoles] = useState<Record<Role, boolean>>({ admin: true, editor: true, viewer: true });
  const fileInput = useRef<HTMLInputElement>(null);

  const canManage = user?.role === "admin" || user?.role === "editor";

  const load = useCallback(async () => {
    try {
      setDocs(await api.listDocuments());
      setError(null);
    } catch (e) {
      setError(api.errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const hasProcessing = docs.some((d) => d.status === "processing");
  useEffect(() => {
    if (!hasProcessing) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [hasProcessing, load]);

  const uploadFiles = async (files: File[]) => {
    if (files.length === 0) return;
    setUploading(true);
    setError(null);
    const selected: Role[] = ["admin", ...ALL_ROLES.filter((r) => r !== "admin" && roles[r])];
    for (const file of files) {
      try {
        await api.uploadDocument(file, selected);
      } catch (e) {
        setError(`${file.name}: ${api.errorText(e)}`);
      }
    }
    setUploading(false);
    await load();
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    void uploadFiles(Array.from(e.dataTransfer.files));
  };

  const remove = async (doc: DocumentItem) => {
    if (!window.confirm(`Xóa tài liệu "${doc.filename}"?`)) return;
    try {
      await api.deleteDocument(doc.id);
      await load();
    } catch (e) {
      setError(api.errorText(e));
    }
  };

  return (
    <div className="mx-auto h-full max-w-4xl space-y-4 overflow-y-auto p-4">
      {canManage && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`rounded-xl border-2 border-dashed p-6 text-center ${
            dragging ? "border-indigo-500 bg-indigo-50" : "border-slate-300 bg-white"
          }`}
        >
          <p className="text-sm text-slate-600">
            Kéo thả tài liệu vào đây hoặc{" "}
            <button
              type="button"
              onClick={() => fileInput.current?.click()}
              className="font-medium text-indigo-600 hover:underline"
            >
              chọn file
            </button>
          </p>
          <p className="mt-1 text-xs text-slate-400">PDF, DOCX, TXT, MD, HTML, CSV, XLSX (tối đa 25MB mỗi file)</p>
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => {
              void uploadFiles(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          <div className="mt-3 flex items-center justify-center gap-4 text-sm text-slate-600">
            <span>Role được đọc:</span>
            {ALL_ROLES.map((r) => (
              <label key={r} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={roles[r]}
                  disabled={r === "admin"}
                  onChange={(e) => setRoles((prev) => ({ ...prev, [r]: e.target.checked }))}
                />
                {r}
              </label>
            ))}
          </div>
          {uploading && <p className="mt-2 text-sm text-indigo-600">Đang tải lên…</p>}
        </div>
      )}

      {error && <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">Tên file</th>
              <th className="px-3 py-2">Trạng thái</th>
              <th className="px-3 py-2">Chunk</th>
              <th className="px-3 py-2">Kích thước</th>
              <th className="px-3 py-2">Role được đọc</th>
              <th className="px-3 py-2">Ngày tải</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                  Đang tải…
                </td>
              </tr>
            )}
            {!loading && docs.length === 0 && (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                  Chưa có tài liệu nào.
                </td>
              </tr>
            )}
            {docs.map((d) => {
              const st = STATUS_STYLE[d.status];
              const canDelete = user?.role === "admin" || (canManage && d.uploaded_by === user?.id);
              return (
                <tr key={d.id} className="border-t border-slate-100">
                  <td className="px-3 py-2 font-medium text-slate-800">{d.filename}</td>
                  <td className="px-3 py-2">
                    <span className={`rounded px-2 py-0.5 text-xs ${st.cls}`}>{st.label}</span>
                    {d.error && <div className="mt-1 max-w-xs text-xs text-red-600">{d.error}</div>}
                  </td>
                  <td className="px-3 py-2 text-slate-600">{d.chunk_count}</td>
                  <td className="px-3 py-2 text-slate-600">{formatSize(d.size_bytes)}</td>
                  <td className="px-3 py-2 text-slate-600">{d.allowed_roles.join(", ")}</td>
                  <td className="px-3 py-2 text-slate-600">{new Date(d.created_at).toLocaleString("vi-VN")}</td>
                  <td className="px-3 py-2 text-right">
                    {canDelete && (
                      <button type="button" onClick={() => void remove(d)} className="text-red-600 hover:underline">
                        Xóa
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}