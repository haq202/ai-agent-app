import type {
  AccessToken,
  Conversation,
  DocumentItem,
  MessageItem,
  Role,
  User,
  GmailStatus,
} from "./types";

// Refresh token nằm trong cookie httpOnly (trình duyệt tự gửi tới /api/auth).
// SESSION_FLAG chỉ là gợi ý "có thể đang có phiên" để tránh gọi refresh vô ích khi chưa đăng nhập.
const SESSION_FLAG = "has_session";
const EXPIRY_MARGIN_MS = 30_000;

let accessToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;
let sessionExpiredHandler: (() => void) | null = null;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function setSessionExpiredHandler(fn: (() => void) | null): void {
  sessionExpiredHandler = fn;
}

function setAccess(token: string | null): void {
  accessToken = token;
  if (token) localStorage.setItem(SESSION_FLAG, "1");
  else localStorage.removeItem(SESSION_FLAG);
}

function hasSessionHint(): boolean {
  return localStorage.getItem(SESSION_FLAG) === "1";
}

function tokenExpiry(token: string): number {
  try {
    const part = token.split(".")[1];
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    return (JSON.parse(json).exp ?? 0) * 1000;
  } catch {
    return 0;
  }
}

function refreshTokens(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    try {
      const res = await fetch("/api/auth/refresh", { method: "POST" });
      if (res.status === 401 || res.status === 403) {
        setAccess(null);
        sessionExpiredHandler?.();
        return false;
      }
      if (!res.ok) return false;
      setAccess(((await res.json()) as AccessToken).access_token);
      return true;
    } catch {
      return false; // lỗi mạng: giữ nguyên, thử lại sau
    }
  })().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

/** Access token còn hạn (tự refresh nếu sắp hết hạn), hoặc null nếu chưa đăng nhập. */
export async function getValidAccessToken(): Promise<string | null> {
  if (accessToken && tokenExpiry(accessToken) - Date.now() > EXPIRY_MARGIN_MS) {
    return accessToken;
  }
  if (!accessToken && !hasSessionHint()) return null;
  await refreshTokens();
  return accessToken;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const data = await res.json();
    const detail = data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const msg = detail
        .map((d) => d?.msg ?? "")
        .filter(Boolean)
        .join("; ");
      if (msg) return msg;
    }
  } catch {
    /* không phải JSON */
  }
  return res.statusText || `HTTP ${res.status}`;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  canRetry = true,
): Promise<T> {
  const token = await getValidAccessToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && canRetry && (await refreshTokens())) {
    return request<T>(path, init, false);
  }
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// ---------- Auth ----------
export async function login(email: string, password: string): Promise<void> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  setAccess(((await res.json()) as AccessToken).access_token);
}

export async function logout(): Promise<void> {
  try {
    await fetch("/api/auth/logout", { method: "POST" });
  } catch {
    /* bỏ qua lỗi mạng, vẫn xóa phiên phía client */
  }
  setAccess(null);
}

export const me = () => request<User>("/api/auth/me");

export async function restoreSession(): Promise<User | null> {
  if (!hasSessionHint()) return null;
  if (!(await refreshTokens())) return null;
  return me();
}

export async function changePassword(
  current: string,
  next: string,
): Promise<void> {
  const res = await request<AccessToken>("/api/auth/change-password", {
    method: "POST",
    body: JSON.stringify({ current_password: current, new_password: next }),
  });
  setAccess(res.access_token);
}

// ---------- Documents ----------
export const listDocuments = () => request<DocumentItem[]>("/api/documents");

export function uploadDocument(
  file: File,
  roles: Role[],
): Promise<DocumentItem> {
  const form = new FormData();
  form.append("file", file);
  form.append("allowed_roles", roles.join(","));
  return request<DocumentItem>("/api/documents", {
    method: "POST",
    body: form,
  });
}

export const deleteDocument = (id: string) =>
  request<void>(`/api/documents/${id}`, { method: "DELETE" });

// ---------- Users ----------
export const listUsers = () => request<User[]>("/api/users");

export const createUser = (body: {
  email: string;
  password: string;
  full_name: string;
  role: Role;
}) =>
  request<User>("/api/users", { method: "POST", body: JSON.stringify(body) });

export const updateUser = (
  id: string,
  body: Partial<Pick<User, "role" | "is_active" | "full_name">>,
) =>
  request<User>(`/api/users/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

// ---------- Conversations ----------
export const listConversations = () =>
  request<Conversation[]>("/api/chat/conversations");

export const getMessages = (id: string) =>
  request<MessageItem[]>(`/api/chat/conversations/${id}/messages`);

export const renameConversation = (id: string, title: string) =>
  request<Conversation>(`/api/chat/conversations/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });

export const deleteConversation = (id: string) =>
  request<void>(`/api/chat/conversations/${id}`, { method: "DELETE" });

// ---------- Gmail ----------
export const gmailStatus = () =>
  request<GmailStatus>("/api/integrations/gmail/status");

export const gmailConnect = () =>
  request<{ authorization_url: string }>("/api/integrations/gmail/connect", {
    method: "POST",
  });

export const gmailSync = () =>
  request<{ started: boolean }>("/api/integrations/gmail/sync", {
    method: "POST",
  });

export const gmailDisconnect = () =>
  request<void>("/api/integrations/gmail", { method: "DELETE" });

export const gmailResync = () =>
  request<{ started: boolean }>("/api/integrations/gmail/resync", {
    method: "POST",
  });
