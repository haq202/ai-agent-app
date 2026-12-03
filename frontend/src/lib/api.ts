import type { DocumentItem, HistoryItem, Role, TokenPair, User } from "./types";

const REFRESH_KEY = "refresh_token";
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

function storeTokens(pair: TokenPair | null): void {
  if (pair) {
    accessToken = pair.access_token;
    localStorage.setItem(REFRESH_KEY, pair.refresh_token);
  } else {
    accessToken = null;
    localStorage.removeItem(REFRESH_KEY);
  }
}

export function hasStoredSession(): boolean {
  return localStorage.getItem(REFRESH_KEY) !== null;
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
  const refreshToken = localStorage.getItem(REFRESH_KEY);
  if (!refreshToken) return Promise.resolve(false);

  refreshInFlight = (async () => {
    try {
      const res = await fetch("/api/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (res.status === 401 || res.status === 403) {
        storeTokens(null);
        sessionExpiredHandler?.();
        return false;
      }
      if (!res.ok) return false;
      storeTokens((await res.json()) as TokenPair);
      return true;
    } catch {
      return false; // lỗi mạng: giữ nguyên phiên, thử lại sau
    }
  })().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

/** Trả về access token còn hạn (tự refresh nếu sắp hết hạn), hoặc null nếu chưa đăng nhập. */
export async function getValidAccessToken(): Promise<string | null> {
  if (accessToken && tokenExpiry(accessToken) - Date.now() > EXPIRY_MARGIN_MS) {
    return accessToken;
  }
  await refreshTokens();
  return accessToken;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const data = await res.json();
    const detail = data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const msg = detail.map((d) => d?.msg ?? "").filter(Boolean).join("; ");
      if (msg) return msg;
    }
  } catch {
    /* không phải JSON */
  }
  return res.statusText || `HTTP ${res.status}`;
}

async function request<T>(path: string, init: RequestInit = {}, canRetry = true): Promise<T> {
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
  storeTokens((await res.json()) as TokenPair);
}

export function logout(): void {
  storeTokens(null);
}

export const me = () => request<User>("/api/auth/me");

export async function restoreSession(): Promise<User | null> {
  if (!hasStoredSession()) return null;
  if (!(await refreshTokens())) return null;
  return me();
}

// ---------- Documents ----------
export const listDocuments = () => request<DocumentItem[]>("/api/documents");

export function uploadDocument(file: File, roles: Role[]): Promise<DocumentItem> {
  const form = new FormData();
  form.append("file", file);
  form.append("allowed_roles", roles.join(","));
  return request<DocumentItem>("/api/documents", { method: "POST", body: form });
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
}) => request<User>("/api/users", { method: "POST", body: JSON.stringify(body) });

export const updateUser = (
  id: string,
  body: Partial<Pick<User, "role" | "is_active" | "full_name">>,
) => request<User>(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify(body) });

// ---------- Chat history ----------
export const getHistory = (limit = 50) =>
  request<HistoryItem[]>(`/api/chat/history?limit=${limit}`);

export const clearHistory = () => request<void>("/api/chat/history", { method: "DELETE" });