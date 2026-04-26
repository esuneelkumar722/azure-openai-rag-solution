import { useEffect, useRef, useState } from "react";
import {
  Button,
  Card,
  Spinner,
  Text,
  Textarea,
  tokens,
} from "@fluentui/react-components";
import { Send24Regular, DocumentText24Regular, ChevronDown20Regular, ChevronUp20Regular } from "@fluentui/react-icons";
import { chatStream } from "../api/api";
import type { ChatMessage, Citation, FrontendConfig, ThoughtStep } from "../api/models";
import { loadSession, newSessionId, saveSession } from "../utils/sessionHistory";

interface ChatProps {
  config: FrontendConfig;
}

let messageIdCounter = 0;
const nextId = () => String(++messageIdCounter);

export function Chat({ config }: ChatProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Each chat session has a stable ID that is sent with every request.
  // When Cosmos history is enabled: the backend loads/saves turns server-side.
  // When Cosmos history is disabled: we load/save from browser localStorage.
  const [sessionId] = useState<string>(() => newSessionId());

  // On mount, restore prior messages from localStorage (browser history fallback).
  // This only applies when Cosmos DB chat history is NOT enabled.
  useEffect(() => {
    if (!config.use_chat_history_cosmos) {
      const prior = loadSession(sessionId);
      if (prior.length > 0) {
        setMessages(prior);
      }
    }
  }, [sessionId, config.use_chat_history_cosmos]);

  // Auto-scroll to bottom when messages update
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const updateLastMessage = (updater: (msg: ChatMessage) => ChatMessage) => {
    setMessages((prev) => {
      const next = [...prev];
      next[next.length - 1] = updater(next[next.length - 1]);
      return next;
    });
  };

  const handleSubmit = async () => {
    if (!input.trim() || isLoading) return;

    const userText = input.trim();
    setInput("");
    setIsLoading(true);

    const userMessage: ChatMessage = {
      id: nextId(),
      role: "user",
      content: userText,
      citations: [],
      thoughts: [],
      isStreaming: false,
    };

    const assistantMessage: ChatMessage = {
      id: nextId(),
      role: "assistant",
      content: "",
      citations: [],
      thoughts: [],
      isStreaming: true,
    };

    setMessages((prev) => [...prev, userMessage, assistantMessage]);

    const history = messages.map((m) => ({ role: m.role, content: m.content }));

    try {
      await chatStream(
        {
          messages: [...history, { role: "user", content: userText }],
          // Always send session_id — backend uses it for Cosmos when enabled
          session_id: sessionId,
          overrides: {
            use_semantic_ranker: config.use_semantic_ranker,
            use_query_rewriting: config.use_query_rewriting,
          },
        },
        {
          onThoughts: (thoughts: ThoughtStep[]) =>
            updateLastMessage((m) => ({ ...m, thoughts })),
          onDelta: (delta: string) =>
            updateLastMessage((m) => ({ ...m, content: m.content + delta })),
          onCitations: (citations: Citation[]) =>
            updateLastMessage((m) => ({ ...m, citations, isStreaming: false })),
          onError: (error: string) =>
            updateLastMessage((m) => ({ ...m, error, isStreaming: false })),
        }
      );
    } catch (err) {
      updateLastMessage((m) => ({
        ...m,
        error: err instanceof Error ? err.message : "Unknown error",
        isStreaming: false,
      }));
    } finally {
      setIsLoading(false);
      // Save to localStorage when Cosmos is not enabled (browser history fallback).
      // This ensures conversation survives page refreshes even without a backend store.
      if (!config.use_chat_history_cosmos) {
        setMessages((current) => {
          saveSession(sessionId, current);
          return current;
        });
      }
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", maxWidth: 900, margin: "0 auto", padding: "0 16px" }}>
      {/* Messages */}
      <div style={{ flex: 1, overflowY: "auto", padding: "24px 0", display: "flex", flexDirection: "column", gap: 16 }}>
        {messages.length === 0 && (
          <div style={{ textAlign: "center", color: tokens.colorNeutralForeground3, marginTop: 80 }}>
            <Text size={500} weight="semibold" block>Ask anything about your documents</Text>
            <Text size={300} block style={{ marginTop: 8 }}>
              Powered by Azure OpenAI · Azure AI Search · Azure Document Intelligence
            </Text>
          </div>
        )}

        {messages.map((msg) => (
          <MessageBubble key={msg.id} message={msg} />
        ))}

        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <div style={{ borderTop: `1px solid ${tokens.colorNeutralStroke2}`, padding: "16px 0", display: "flex", gap: 8, alignItems: "flex-end" }}>
        <Textarea
          style={{ flex: 1 }}
          placeholder="Ask a question about your documents... (Enter to send, Shift+Enter for new line)"
          value={input}
          onChange={(_, d) => setInput(d.value)}
          onKeyDown={handleKeyDown}
          resize="vertical"
          disabled={isLoading}
        />
        <Button
          appearance="primary"
          icon={isLoading ? <Spinner size="tiny" /> : <Send24Regular />}
          onClick={handleSubmit}
          disabled={isLoading || !input.trim()}
          style={{ minWidth: 48, height: 48 }}
        />
      </div>
    </div>
  );
}

// ---- Sub-components ----

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";
  const [showThoughts, setShowThoughts] = useState(false);

  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: isUser ? "flex-end" : "flex-start", gap: 8 }}>
      <Card
        style={{
          maxWidth: "80%",
          backgroundColor: isUser ? tokens.colorBrandBackground2 : tokens.colorNeutralBackground1,
          padding: "12px 16px",
        }}
      >
        <Text style={{ whiteSpace: "pre-wrap", lineHeight: "1.6" }}>
          {message.content}
          {message.isStreaming && <span style={{ animation: "blink 1s step-end infinite" }}>▌</span>}
        </Text>

        {message.error && (
          <Text style={{ color: tokens.colorPaletteRedForeground1, marginTop: 8 }} block>
            Error: {message.error}
          </Text>
        )}
      </Card>

      {/* Citations */}
      {message.citations.length > 0 && (
        <div style={{ maxWidth: "80%", display: "flex", flexWrap: "wrap", gap: 6 }}>
          {message.citations.map((c) => (
            <CitationChip key={c.id} citation={c} />
          ))}
        </div>
      )}

      {/* Thoughts toggle */}
      {message.thoughts.length > 0 && !message.isStreaming && (
        <div style={{ maxWidth: "80%" }}>
          <Button
            appearance="subtle"
            size="small"
            icon={showThoughts ? <ChevronUp20Regular /> : <ChevronDown20Regular />}
            onClick={() => setShowThoughts((v) => !v)}
          >
            {showThoughts ? "Hide" : "Show"} analysis
          </Button>
          {showThoughts && <ThoughtsPanel thoughts={message.thoughts} />}
        </div>
      )}
    </div>
  );
}

function CitationChip({ citation }: { citation: Citation }) {
  return (
    <a href={citation.url} target="_blank" rel="noopener noreferrer" style={{ textDecoration: "none" }}>
      <Card style={{ padding: "4px 10px", cursor: "pointer", display: "flex", alignItems: "center", gap: 4 }}>
        <DocumentText24Regular style={{ fontSize: 14, color: tokens.colorBrandForeground1 }} />
        <Text size={100} style={{ color: tokens.colorBrandForeground1 }}>
          {citation.title}
        </Text>
      </Card>
    </a>
  );
}

function ThoughtsPanel({ thoughts }: { thoughts: ThoughtStep[] }) {
  return (
    <Card style={{ marginTop: 8, padding: 12, backgroundColor: tokens.colorNeutralBackground2 }}>
      {thoughts.map((t, i) => (
        <div key={i} style={{ marginBottom: i < thoughts.length - 1 ? 10 : 0 }}>
          <Text size={200} weight="semibold" block style={{ color: tokens.colorNeutralForeground2 }}>
            {t.title}
          </Text>
          <Text size={200} block style={{ color: tokens.colorNeutralForeground3 }}>
            {t.description}
          </Text>
        </div>
      ))}
    </Card>
  );
}
