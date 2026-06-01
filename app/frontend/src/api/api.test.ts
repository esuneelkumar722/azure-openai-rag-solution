import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  getConfig,
  chatStream,
  setTokenProvider,
  uploadDocument,
  submitFeedback,
  exportConversation,
  listDocuments,
  deleteDocument,
  synthesizeSpeech,
} from "./api";
import type { StreamCallbacks } from "./api";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** Build a ReadableStream from NDJSON lines */
function ndjsonStream(lines: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const payload = lines.join("\n") + "\n";
  return new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
}

/** Shorthand for a successful JSON Response */
function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Shorthand for a streaming Response (NDJSON) */
function streamResponse(lines: string[], status = 200): Response {
  return new Response(ndjsonStream(lines), { status });
}

/** Shorthand for an error Response with a JSON detail */
function errorResponse(detail: string, status = 400): Response {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function noopCallbacks(): StreamCallbacks & {
  calls: Record<string, unknown[][]>;
} {
  const calls: Record<string, unknown[][]> = {
    onThoughts: [],
    onDelta: [],
    onCitations: [],
    onUsage: [],
    onError: [],
  };
  return {
    calls,
    onThoughts: (...args: unknown[]) => calls.onThoughts.push(args),
    onDelta: (...args: unknown[]) => calls.onDelta.push(args),
    onCitations: (...args: unknown[]) => calls.onCitations.push(args),
    onUsage: (...args: unknown[]) => calls.onUsage.push(args),
    onError: (...args: unknown[]) => calls.onError.push(args),
  } as unknown as StreamCallbacks & { calls: Record<string, unknown[][]> };
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe("api", () => {
  beforeEach(() => {
    // Reset token provider before each test
    setTokenProvider(null as never);
    vi.restoreAllMocks();
  });

  // ── getConfig ──────────────────────────────────────────────────────────

  describe("getConfig", () => {
    it("returns parsed config on success", async () => {
      const mockConfig = { use_vectors: true, use_authentication: false };
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        jsonResponse(mockConfig),
      );

      const result = await getConfig();
      expect(result).toEqual(mockConfig);
      expect(fetch).toHaveBeenCalledWith("/v1/config");
    });

    it("throws on non-ok response", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 500 }),
      );
      await expect(getConfig()).rejects.toThrow(
        "Failed to load app configuration",
      );
    });
  });

  // ── chatStream ─────────────────────────────────────────────────────────

  describe("chatStream", () => {
    const request = { messages: [{ role: "user" as const, content: "hello" }] };

    it("dispatches thoughts chunk", async () => {
      const thoughts = [{ title: "step1", description: "desc" }];
      const line = JSON.stringify({ type: "thoughts", thoughts });
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse([line]),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onThoughts).toHaveLength(1);
      expect(cb.calls.onThoughts[0][0]).toEqual(thoughts);
    });

    it("dispatches delta chunks", async () => {
      const lines = [
        JSON.stringify({ type: "delta", content: "Hello" }),
        JSON.stringify({ type: "delta", content: " world" }),
      ];
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse(lines),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onDelta).toHaveLength(2);
      expect(cb.calls.onDelta[0][0]).toBe("Hello");
      expect(cb.calls.onDelta[1][0]).toBe(" world");
    });

    it("dispatches citations chunk", async () => {
      const citations = [
        {
          id: "1",
          title: "doc",
          url: "/doc",
          snippet: "...",
          relevance_pct: 85,
        },
      ];
      const line = JSON.stringify({ type: "citations", citations });
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse([line]),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onCitations).toHaveLength(1);
      expect(cb.calls.onCitations[0][0]).toEqual(citations);
    });

    it("dispatches usage chunk", async () => {
      const usage = {
        type: "usage",
        prompt_tokens: 100,
        completion_tokens: 50,
        total_tokens: 150,
        estimated_cost_usd: 0.001,
        chunks_retrieved: 5,
      };
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse([JSON.stringify(usage)]),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onUsage).toHaveLength(1);
      expect(cb.calls.onUsage[0][0]).toMatchObject({
        prompt_tokens: 100,
        completion_tokens: 50,
      });
    });

    it("dispatches error chunk", async () => {
      const line = JSON.stringify({ type: "error", message: "blocked" });
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse([line]),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onError).toHaveLength(1);
      expect(cb.calls.onError[0][0]).toBe("blocked");
    });

    it("skips malformed JSON lines without crashing", async () => {
      const lines = [
        "not valid json",
        JSON.stringify({ type: "delta", content: "ok" }),
        "{broken",
      ];
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse(lines),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      // Only the valid delta should come through
      expect(cb.calls.onDelta).toHaveLength(1);
      expect(cb.calls.onDelta[0][0]).toBe("ok");
    });

    it("skips blank lines", async () => {
      const lines = [
        "",
        "  ",
        JSON.stringify({ type: "delta", content: "hi" }),
      ];
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse(lines),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onDelta).toHaveLength(1);
    });

    it("throws on non-ok response", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 500 }),
      );
      await expect(chatStream(request, noopCallbacks())).rejects.toThrow(
        "Request failed with status 500",
      );
    });

    it("includes auth header when token provider is set", async () => {
      setTokenProvider(async () => "test-token");
      const line = JSON.stringify({ type: "delta", content: "hi" });
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        streamResponse([line]),
      );

      await chatStream(request, noopCallbacks());

      const [, opts] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      expect(opts.headers).toHaveProperty("Authorization", "Bearer test-token");
    });

    it("handles multi-chunk streaming (split across reads)", async () => {
      const encoder = new TextEncoder();
      const line1 = JSON.stringify({ type: "delta", content: "A" }) + "\n";
      const line2 = JSON.stringify({ type: "delta", content: "B" }) + "\n";

      // Simulate the stream delivering data in two reads
      let readCount = 0;
      const stream = new ReadableStream<Uint8Array>({
        pull(controller) {
          if (readCount === 0) {
            controller.enqueue(encoder.encode(line1));
          } else if (readCount === 1) {
            controller.enqueue(encoder.encode(line2));
          } else {
            controller.close();
          }
          readCount++;
        },
      });

      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(stream, { status: 200 }),
      );

      const cb = noopCallbacks();
      await chatStream(request, cb);
      expect(cb.calls.onDelta).toHaveLength(2);
      expect(cb.calls.onDelta[0][0]).toBe("A");
      expect(cb.calls.onDelta[1][0]).toBe("B");
    });
  });

  // ── uploadDocument ─────────────────────────────────────────────────────

  describe("uploadDocument", () => {
    it("sends file as FormData and returns result", async () => {
      const result = { filename: "test.pdf", chunks_indexed: 5 };
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(jsonResponse(result));

      const file = new File(["content"], "test.pdf", {
        type: "application/pdf",
      });
      const response = await uploadDocument(file);

      expect(response).toEqual(result);
      const [url, opts] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      expect(url).toBe("/v1/upload");
      expect(opts.method).toBe("POST");
      expect(opts.body).toBeInstanceOf(FormData);
    });

    it("throws with detail on error", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        errorResponse("File too large", 413),
      );

      const file = new File(["x"], "big.pdf");
      await expect(uploadDocument(file)).rejects.toThrow("File too large");
    });
  });

  // ── submitFeedback ─────────────────────────────────────────────────────

  describe("submitFeedback", () => {
    it("sends correct payload", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 204 }),
      );

      await submitFeedback("sess1", "msg1", "up", "great answer");

      const [url, opts] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      expect(url).toBe("/v1/feedback");
      expect(JSON.parse(opts.body)).toEqual({
        session_id: "sess1",
        message_id: "msg1",
        rating: "up",
        comment: "great answer",
      });
    });
  });

  // ── exportConversation ─────────────────────────────────────────────────

  describe("exportConversation", () => {
    it("returns text content", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response("markdown content", { status: 200 }),
      );

      const result = await exportConversation("sess1");
      expect(result).toBe("markdown content");
      expect(fetch).toHaveBeenCalledWith(
        "/v1/history/sess1/export",
        expect.objectContaining({}),
      );
    });

    it("throws on error", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 404 }),
      );
      await expect(exportConversation("nope")).rejects.toThrow(
        "Export failed: 404",
      );
    });
  });

  // ── listDocuments ──────────────────────────────────────────────────────

  describe("listDocuments", () => {
    it("returns document list", async () => {
      const docs = [{ filename: "a.pdf", status: "indexed", chunks: 3 }];
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(jsonResponse(docs));

      const result = await listDocuments();
      expect(result).toEqual(docs);
    });

    it("throws on error", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 500 }),
      );
      await expect(listDocuments()).rejects.toThrow(
        "Failed to list documents: 500",
      );
    });
  });

  // ── deleteDocument ─────────────────────────────────────────────────────

  describe("deleteDocument", () => {
    it("URL-encodes the filename", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        new Response(null, { status: 204 }),
      );

      await deleteDocument("my file (1).pdf");

      const [url] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      expect(url).toBe("/v1/documents/my%20file%20(1).pdf");
    });

    it("throws with detail on error", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        errorResponse("Not found", 404),
      );
      await expect(deleteDocument("x.pdf")).rejects.toThrow("Not found");
    });
  });

  // ── synthesizeSpeech ───────────────────────────────────────────────────

  describe("synthesizeSpeech", () => {
    it("returns audio blob", async () => {
      const blob = new Blob(["audio"], { type: "audio/mpeg" });
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
        ok: true,
        status: 200,
        blob: async () => blob,
      } as unknown as Response);

      const result = await synthesizeSpeech("hello", "en-US-JennyNeural");
      expect(result).toBeInstanceOf(Blob);
    });

    it("throws with detail on error", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
        errorResponse("TTS unavailable", 503),
      );
      await expect(
        synthesizeSpeech("hello", "en-US-JennyNeural"),
      ).rejects.toThrow("TTS unavailable");
    });
  });

  // ── Token provider / auth headers ──────────────────────────────────────

  describe("auth headers", () => {
    it("no auth header when provider returns null", async () => {
      setTokenProvider(async () => null);
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(jsonResponse({}));

      await getConfig();

      const [, opts] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      // getConfig does not pass custom headers
      expect(opts).toBeUndefined();
    });

    it("no auth header when no provider is set", async () => {
      vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(jsonResponse([]));
      await listDocuments();

      const [, opts] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
      expect(opts.headers).not.toHaveProperty("Authorization");
    });
  });
});
