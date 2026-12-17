export type Role = "admin" | "editor" | "viewer";
export const ALL_ROLES: Role[] = ["admin", "editor", "viewer"];

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
}

export interface AccessToken {
  access_token: string;
  token_type: string;
}

export interface Source {
  index: number;
  doc_id: string;
  filename: string;
  location: string;
  chunk_index: number | null;
  score: number;
  snippet: string;
  url?: string | null;
}

export interface DocumentItem {
  id: string;
  filename: string;
  size_bytes: number;
  status: "processing" | "ready" | "failed";
  error: string | null;
  chunk_count: number;
  allowed_roles: Role[];
  uploaded_by: string;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
}

export interface MessageItem {
  id: number;
  role: "user" | "assistant";
  content: string;
  sources: Source[] | null;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  usedFallback?: boolean;
  error?: boolean;
  streaming?: boolean;
  dbId?: number;
  status?: string;
}

export type ChatEvent =
  | { type: "ready" }
  | { type: "conversation"; id: string; title: string }
  | { type: "status"; text: string }
  | { type: "retrieval"; candidates: number }
  | { type: "sources"; sources: Source[] }
  | { type: "token"; content: string }
  | { type: "user_saved"; id: number }
  | { type: "assistant_saved"; id: number }
  | { type: "done"; used_fallback: boolean }
  | { type: "error"; message: string }
  | { type: "answer_fix"; content: string };
export interface GmailStatus {
  configured: boolean;
  connected: boolean;
  needs_reauth: boolean;
  last_sync_at: string | null;
  last_sync_status: "ok" | "partial" | "error" | null;
  last_sync_error: string | null;
  thread_count: number;
  query: string;
  sync: {
    running: boolean;
    phase: string;
    total: number;
    done: number;
    failed: number;
    remaining: number;
    first_error: string | null;
  };
}
