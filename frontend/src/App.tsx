import { useState } from "react";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { ChangePasswordDialog } from "./components/ChangePasswordDialog";
import { ChatPage } from "./pages/ChatPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { LoginPage } from "./pages/LoginPage";
import { UsersPage } from "./pages/UsersPage";

type View = "chat" | "documents" | "users";

function Main() {
  const { user, logout } = useAuth();
  const [view, setView] = useState<View>("chat");
  const [changingPassword, setChangingPassword] = useState(false);
  if (!user) return null;

  const tabs: { id: View; label: string }[] = [
    { id: "chat", label: "Chat" },
    { id: "documents", label: "Tài liệu" },
    ...(user.role === "admin" ? [{ id: "users" as View, label: "Người dùng" }] : []),
  ];

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2">
        <nav className="flex gap-1">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setView(t.id)}
              className={`rounded-md px-3 py-1.5 text-sm font-medium ${
                view === t.id ? "bg-indigo-600 text-white" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <div className="flex items-center gap-3 text-sm text-slate-600">
          <span className="hidden sm:inline">
            {user.email} <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{user.role}</span>
          </span>
          <button type="button" onClick={() => setChangingPassword(true)} className="text-slate-500 hover:text-indigo-600">
            Đổi mật khẩu
          </button>
          <button type="button" onClick={() => void logout()} className="text-slate-500 hover:text-red-600">
            Đăng xuất
          </button>
        </div>
      </header>

      <main className="min-h-0 flex-1 bg-slate-50">
        {/* ChatPage luôn được giữ mounted để không mất kết nối và nội dung khi chuyển tab */}
        <div className={view === "chat" ? "h-full" : "hidden"}>
          <ChatPage />
        </div>
        {view === "documents" && <DocumentsPage />}
        {view === "users" && user.role === "admin" && <UsersPage />}
      </main>

      {changingPassword && <ChangePasswordDialog onClose={() => setChangingPassword(false)} />}
    </div>
  );
}

function Shell() {
  const { user, loading } = useAuth();
  if (loading) {
    return <div className="flex h-full items-center justify-center text-slate-400">Đang tải…</div>;
  }
  return user ? <Main /> : <LoginPage />;
}

export default function App() {
  return (
    <AuthProvider>
      <Shell />
    </AuthProvider>
  );
}