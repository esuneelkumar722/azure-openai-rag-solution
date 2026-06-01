import type {
  ChatRequest,
  Citation,
  DocumentInfo,
  FrontendConfig,
  StreamChunk,
  ThoughtStep,
  UsageInfo,
} from "./models";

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
  const res = await fetch("/v1/config");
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

  const res = await fetch("/v1/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(request),
    signal,
  });

  if (res.status === 401) {
    throw new Error("You must be signed in to chat. Please use the Sign in button above.");
  }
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

export async function uploadDocument(
  file: File,
): Promise<{ filename: string; chunks_indexed: number }> {
  const authHeaders = await _authHeaders();
  const form = new FormData();
  form.append("file", file);

  const res = await fetch("/v1/upload", {
    method: "POST",
    headers: authHeaders,
    body: form,
  });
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
  comment = "",
): Promise<void> {
  const authHeaders = await _authHeaders();
  await fetch("/v1/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({
      session_id: sessionId,
      message_id: messageId,
      rating,
      comment,
    }),
  });
}

export async function exportConversation(sessionId: string): Promise<string> {
  const authHeaders = await _authHeaders();
  const res = await fetch(`/v1/history/${sessionId}/export`, {
    headers: authHeaders,
  });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  return res.text();
}

// ─── Documents API (feature: use_user_upload) ─────────────────────────────────

/**
 * Lists documents uploaded by the current user.
 * When auth is off, returns the shared corpus visible to everyone.
 */
export async function listDocuments(): Promise<DocumentInfo[]> {
  const authHeaders = await _authHeaders();
  const res = await fetch("/v1/documents", { headers: authHeaders });
  if (!res.ok) throw new Error(`Failed to list documents: ${res.status}`);
  return res.json() as Promise<DocumentInfo[]>;
}

/**
 * Deletes a document from blob storage and the search index.
 * @throws Error with the backend's detail message on failure.
 */
export async function deleteDocument(filename: string): Promise<void> {
  const authHeaders = await _authHeaders();
  const res = await fetch(`/v1/documents/${encodeURIComponent(filename)}`, {
    method: "DELETE",
    headers: authHeaders,
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(detail.detail ?? "Delete failed");
  }
}

// ─── Speech API (feature: use_speech_output) ──────────────────────────────────

/**
 * Calls the backend TTS endpoint and returns the audio as a Blob (audio/mpeg).
 * Caller is responsible for releasing the resulting object URL.
 */
export async function synthesizeSpeech(
  text: string,
  voice: string,
): Promise<Blob> {
  const authHeaders = await _authHeaders();
  const res = await fetch("/v1/speech", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ text, voice }),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(detail.detail ?? `Speech synthesis failed: ${res.status}`);
  }
  return res.blob();
}
