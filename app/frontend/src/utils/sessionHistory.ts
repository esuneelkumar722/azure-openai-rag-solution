/**
 * Browser-side chat history using localStorage.
 *
 * Used when USE_CHAT_HISTORY_COSMOS=false so users still get history
 * persistence across page refreshes without needing the Cosmos feature.
 *
 * When Cosmos IS enabled, the backend handles history and this module is unused.
 *
 * Storage format:
 *   localStorage["rag_sessions"] = JSON array of SessionRecord
 *   Each session stores the messages and a generated title (first user message).
 */

import type { ChatMessage } from "../api/models";

const STORAGE_KEY = "rag_sessions";
const MAX_SESSIONS = 20; // keep last 20 sessions to avoid unbounded growth
const MAX_MESSAGES = 100; // per session

export interface SessionRecord {
  session_id: string;
  title: string; // first user message (truncated) — shown in sidebar
  messages: ChatMessage[];
  updated_at: number; // unix timestamp
}

export function loadSessions(): SessionRecord[] {
  try {
    return JSON.parse(
      localStorage.getItem(STORAGE_KEY) ?? "[]",
    ) as SessionRecord[];
  } catch {
    return [];
  }
}

export function loadSession(session_id: string): ChatMessage[] {
  const sessions = loadSessions();
  return sessions.find((s) => s.session_id === session_id)?.messages ?? [];
}

export function saveSession(session_id: string, messages: ChatMessage[]): void {
  const sessions = loadSessions().filter((s) => s.session_id !== session_id);
  const title =
    messages.find((m) => m.role === "user")?.content.slice(0, 60) ??
    "New conversation";

  sessions.unshift({
    session_id,
    title,
    messages: messages.slice(-MAX_MESSAGES),
    updated_at: Date.now(),
  });

  // Trim to max sessions
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify(sessions.slice(0, MAX_SESSIONS)),
  );
}

export function deleteSession(session_id: string): void {
  const sessions = loadSessions().filter((s) => s.session_id !== session_id);
  localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
}

/**
 * Removes every persisted session. Called on sign-out so the next user
 * on a shared browser does not inherit the previous user's chat history.
 */
export function clearAllSessions(): void {
  localStorage.removeItem(STORAGE_KEY);
}

export function newSessionId(): string {
  return crypto.randomUUID();
}
