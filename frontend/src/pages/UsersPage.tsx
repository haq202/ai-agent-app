import { useCallback, useEffect, useState, type FormEvent } from "react";
import * as api from "../lib/api";
import { useAuth } from "../auth/AuthContext";
import { ALL_ROLES, type Role, type User } from "../lib/types";

export function UsersPage() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setUsers(await api.listUsers());
      setError(null);
    } catch (e) {
      setError(api.errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createUser({ email: email.trim(), password, full_name: fullName.trim(), role });
      setEmail("");
      setFullName("");
      setPassword("");
      setRole("viewer");
      await load();
    } catch (err) {
      setError(api.errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const update = async (id: string, body: Partial<Pick<User, "role" | "is_active">>) => {
    try {
      const updated = await api.updateUser(id, body);
      setUsers((prev) => prev.map((u) => (u.id === id ? updated : u)));
      setError(null);
    } catch (err) {
      setError(api.errorText(err));
    }
  };

  return (
    <div className="mx-auto h-full max-w-4xl space-y-4 overflow-y-auto p-4">
      <form onSubmit={create} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-5">
        <input
          type="email"
          required
          placeholder="Email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm sm:col-span-2"
        />
        <input
          placeholder="Họ tên"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm"
        />
        <input
          type="password"
          required
          minLength={8}
          placeholder="Mật khẩu (≥ 8 ký tự)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-md border border-slate-300 px-3 py-2 text-sm"
        />
        <div className="flex gap-2">
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
            className="flex-1 rounded-md border border-slate-300 px-2 py-2 text-sm"
          >
            {ALL_ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={busy}
            className="rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
          >
            Tạo
          </button>
        </div>
      </form>

      {error && <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-3 py-2">Email</th>
              <th className="px-3 py-2">Họ tên</th>
              <th className="px-3 py-2">Role</th>
              <th className="px-3 py-2">Trạng thái</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => {
              const isSelf = u.id === me?.id;
              return (
                <tr key={u.id} className="border-t border-slate-100">
                  <td className="px-3 py-2 font-medium text-slate-800">
                    {u.email}
                    {isSelf && <span className="ml-2 text-xs text-slate-400">(bạn)</span>}
                  </td>
                  <td className="px-3 py-2 text-slate-600">{u.full_name}</td>
                  <td className="px-3 py-2">
                    <select
                      value={u.role}
                      disabled={isSelf}
                      onChange={(e) => void update(u.id, { role: e.target.value as Role })}
                      className="rounded-md border border-slate-300 px-2 py-1 text-sm disabled:bg-slate-100"
                    >
                      {ALL_ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      disabled={isSelf}
                      onClick={() => void update(u.id, { is_active: !u.is_active })}
                      className={`rounded px-2 py-0.5 text-xs disabled:opacity-50 ${
                        u.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"
                      }`}
                    >
                      {u.is_active ? "Đang hoạt động" : "Đã khóa"}
                    </button>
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