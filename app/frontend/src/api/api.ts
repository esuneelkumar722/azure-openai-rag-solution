import type { ChatRequest, Citation, FrontendConfig, StreamChunk, ThoughtStep, UsageInfo } from "./models";

// Auth token provider — set by App.tsx when authentication is enabled.
// This indirection avoids circular imports and lets the MSAL instance live in the React tree.
let _getToken: (() => Promise<string | null>) | null = null;

export function setTokenProvider(fn: () => Promise<string | null>): void {
  _getToken = fn;
}

async function _authHeaders(): Promise<Record<string, string>> {
  if (!_getToken) return {};
  const token = await _getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function getConfig(): Promise<FrontendConfig> {
  const res = await fetch("/config");
  if (!res.ok) throw new Error("Failed to load app configuration");
  return res.json() as Promise<FrontendConfig>;
}

export interface StreamCallbacks {
  onThoughts: (thoughts: ThoughtStep[]) => void;
  onDelta: (content: string) => void;
  onCitations: (citations: Citation[]) => void;
  onUsage?: (usage: UsageInfo) => void;
  onError: (message: string) => void;
}

export async function chatStream(
  request: ChatRequest,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const authHeaders = await _authHeaders();

  const res = await fetch("/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(request),
    signal,
  });

  if (!res.ok || !res.body) {
    throw new Error(`Request failed with status ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const chunk = JSON.parse(line) as StreamChunk;
          switch (chunk.type) {
            case "thoughts":
              callbacks.onThoughts(chunk.thoughts);
              break;
            case "delta":
              callbacks.onDelta(chunk.content);
              break;
            case "citations":
              callbacks.onCitations(chunk.citations);
              break;
            case "usage":
              callbacks.onUsage?.({
                prompt_tokens: chunk.prompt_tokens,
                completion_tokens: chunk.completion_tokens,
                total_tokens: chunk.total_tokens,
                estimated_cost_usd: chunk.estimated_cost_usd,
                chunks_retrieved: chunk.chunks_retrieved,
              });
              break;
            case "error":
              callbacks.onError(chunk.message);
              break;
          }
        } catch {
          // Skip malformed JSON lines — stream continues
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export async function uploadDocument(file: File): Promise<{ filename: string; chunks_indexed: number }> {
  const authHeaders = await _authHeaders();
  const form = new FormData();
  form.append("file", file);

  const res = await fetch("/upload", { method: "POST", headers: authHeaders, body: form });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(detail.detail ?? "Upload failed");
  }
  return res.json();
}

export async function submitFeedback(
  sessionId: string,
  messageId: string,
  rating: "up" | "down",
  comment = ""
): Promise<void> {
  const authHeaders = await _authHeaders();
  await fetch("/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId, message_id: messageId, rating, comment }),
  });
}

export async function exportConversation(sessionId: string): Promise<string> {
  const authHeaders = await _authHeaders();
  const res = await fetch(`/history/${sessionId}/export`, { headers: authHeaders });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  return res.text();
}
