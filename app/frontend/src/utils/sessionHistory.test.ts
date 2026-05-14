import { describe, it, expect, beforeEach, vi } from "vitest";
import {
  loadSessions,
  loadSession,
  saveSession,
  deleteSession,
  clearAllSessions,
  newSessionId,
} from "./sessionHistory";
import type { ChatMessage } from "../api/models";

const STORAGE_KEY = "rag_sessions";

function makeMessage(role: "user" | "assistant", content: string): ChatMessage {
  return {
    id: crypto.randomUUID(),
    role,
    content,
    citations: [],
    thoughts: [],
    isStreaming: false,
  };
}

describe("sessionHistory", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  describe("loadSessions", () => {
    it("returns empty array when storage is empty", () => {
      expect(loadSessions()).toEqual([]);
    });

    it("returns empty array on corrupt JSON", () => {
      localStorage.setItem(STORAGE_KEY, "not valid json{{{");
      expect(loadSessions()).toEqual([]);
    });

    it("returns stored sessions", () => {
      const sessions = [
        { session_id: "s1", title: "Test", messages: [], updated_at: 1 },
      ];
      localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
      expect(loadSessions()).toEqual(sessions);
    });
  });

  describe("loadSession", () => {
    it("returns empty array for unknown session", () => {
      expect(loadSession("nonexistent")).toEqual([]);
    });

    it("returns messages for a known session", () => {
      const msg = makeMessage("user", "hello");
      const sessions = [
        { session_id: "s1", title: "Test", messages: [msg], updated_at: 1 },
      ];
      localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
      expect(loadSession("s1")).toEqual([msg]);
    });
  });

  describe("saveSession", () => {
    it("creates a new session with title from first user message", () => {
      const msgs = [makeMessage("user", "What is the PTO policy?")];
      saveSession("s1", msgs);

      const stored = loadSessions();
      expect(stored).toHaveLength(1);
      expect(stored[0].session_id).toBe("s1");
      expect(stored[0].title).toBe("What is the PTO policy?");
      expect(stored[0].messages).toHaveLength(1);
    });

    it("truncates title to 60 characters", () => {
      const longContent = "A".repeat(100);
      const msgs = [makeMessage("user", longContent)];
      saveSession("s1", msgs);

      expect(loadSessions()[0].title).toBe("A".repeat(60));
    });

    it("defaults title when no user message exists", () => {
      const msgs = [makeMessage("assistant", "Hello there")];
      saveSession("s1", msgs);
      expect(loadSessions()[0].title).toBe("New conversation");
    });

    it("upserts existing session (removes old, adds to front)", () => {
      saveSession("s1", [makeMessage("user", "first")]);
      saveSession("s2", [makeMessage("user", "second")]);
      saveSession("s1", [makeMessage("user", "updated")]);

      const sessions = loadSessions();
      expect(sessions).toHaveLength(2);
      expect(sessions[0].session_id).toBe("s1");
      expect(sessions[0].title).toBe("updated");
    });

    it("caps messages at MAX_MESSAGES (100)", () => {
      const msgs: ChatMessage[] = [];
      for (let i = 0; i < 120; i++) {
        msgs.push(makeMessage("user", `msg ${i}`));
      }
      saveSession("s1", msgs);

      const stored = loadSession("s1");
      expect(stored).toHaveLength(100);
      // Keeps the last 100 (most recent)
      expect(stored[0].content).toBe("msg 20");
    });

    it("caps sessions at MAX_SESSIONS (20)", () => {
      for (let i = 0; i < 25; i++) {
        saveSession(`s${i}`, [makeMessage("user", `session ${i}`)]);
      }

      const sessions = loadSessions();
      expect(sessions).toHaveLength(20);
      // Most recent session is first
      expect(sessions[0].session_id).toBe("s24");
    });
  });

  describe("deleteSession", () => {
    it("removes the specified session", () => {
      saveSession("s1", [makeMessage("user", "one")]);
      saveSession("s2", [makeMessage("user", "two")]);
      deleteSession("s1");

      const sessions = loadSessions();
      expect(sessions).toHaveLength(1);
      expect(sessions[0].session_id).toBe("s2");
    });

    it("is a no-op for nonexistent session", () => {
      saveSession("s1", [makeMessage("user", "one")]);
      deleteSession("nonexistent");
      expect(loadSessions()).toHaveLength(1);
    });
  });

  describe("clearAllSessions", () => {
    it("removes every stored session", () => {
      saveSession("s1", [makeMessage("user", "one")]);
      saveSession("s2", [makeMessage("user", "two")]);
      expect(loadSessions()).toHaveLength(2);

      clearAllSessions();
      expect(loadSessions()).toEqual([]);
    });

    it("is a no-op when storage is already empty", () => {
      expect(() => clearAllSessions()).not.toThrow();
      expect(loadSessions()).toEqual([]);
    });
  });

  describe("newSessionId", () => {
    it("returns a valid UUID string", () => {
      const id = newSessionId();
      expect(id).toMatch(
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
      );
    });

    it("returns unique IDs", () => {
      const ids = new Set(Array.from({ length: 50 }, () => newSessionId()));
      expect(ids.size).toBe(50);
    });
  });
});
