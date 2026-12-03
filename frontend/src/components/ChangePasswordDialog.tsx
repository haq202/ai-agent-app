import { useState, type FormEvent } from "react";
import * as api from "../lib/api";

export function ChangePasswordDialog({ onClose }: { onClose: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== confirm) {
      setError("Mật khẩu mới và phần nhập lại không khớp");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.changePassword(current, next);
      setDone(true);
    } catch (err) {
      setError(api.errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500";

  return (
    <div className="fixed inset-0 z-30 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-sm rounded-xl bg-white p-6 shadow-lg">
        <h2 className="mb-4 text-lg font-semibold text-slate-800">Đổi mật khẩu</h2>
        {done ? (
          <div className="space-y-4">
            <p className="text-sm text-emerald-700">
              Đã đổi mật khẩu. Các thiết bị khác sẽ phải đăng nhập lại.
            </p>
            <button
              type="button"
              onClick={onClose}
              className="w-full rounded-md bg-indigo-600 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              Đóng
            </button>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-3">
            <label className="block text-sm text-slate-600">
              Mật khẩu hiện tại
              <input type="password" required value={current} onChange={(e) => setCurrent(e.target.value)} className={input} />
            </label>
            <label className="block text-sm text-slate-600">
              Mật khẩu mới (≥ 8 ký tự)
              <input type="password" required minLength={8} value={next} onChange={(e) => setNext(e.target.value)} className={input} />
            </label>
            <label className="block text-sm text-slate-600">
              Nhập lại mật khẩu mới
              <input type="password" required minLength={8} value={confirm} onChange={(e) => setConfirm(e.target.value)} className={input} />
            </label>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={onClose} className="rounded-md px-3 py-2 text-sm text-slate-600 hover:bg-slate-100">
                Hủy
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
              >
                {busy ? "Đang lưu…" : "Đổi mật khẩu"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}