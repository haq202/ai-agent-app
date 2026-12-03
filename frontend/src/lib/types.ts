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
}

export type ChatEvent =
  | { type: "ready" }
  | { type: "conversation"; id: string; title: string }
  | { type: "sources"; sources: Source[] }
  | { type: "token"; content: string }
  | { type: "done"; used_fallback: boolean }
  | { type: "error"; message: string };