import type { ChatRequest, Citation, FrontendConfig, StreamChunk, ThoughtStep } from "./models";

export async function getConfig(): Promise<FrontendConfig> {
  const res = await fetch("/config");
  if (!res.ok) throw new Error("Failed to load app configuration");
  return res.json() as Promise<FrontendConfig>;
}

export interface StreamCallbacks {
  onThoughts: (thoughts: ThoughtStep[]) => void;
  onDelta: (content: string) => void;
  onCitations: (citations: Citation[]) => void;
  onError: (message: string) => void;
}

export async function chatStream(request: ChatRequest, callbacks: StreamCallbacks): Promise<void> {
  const res = await fetch("/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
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
      // Keep the last (potentially incomplete) line in the buffer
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
