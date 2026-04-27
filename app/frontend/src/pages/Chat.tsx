import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import {
  Badge,
  Button,
  Text,
  Textarea,
  tokens,
} from "@fluentui/react-components";
import {
  ArrowCounterclockwise24Regular,
  ArrowDownload24Regular,
  ChevronDown20Regular,
  ChevronUp20Regular,
  DocumentText24Regular,
  Send24Regular,
  Sparkle24Filled,
  Stop24Regular,
  ThumbDislike24Regular,
  ThumbLike24Regular,
} from "@fluentui/react-icons";
import { chatStream, exportConversation, submitFeedback } from "../api/api";
import type { ChatMessage, Citation, FrontendConfig } from "../api/models";
import { loadSession, newSessionId, saveSession } from "../utils/sessionHistory";

// Inject keyframe animations once
const styleEl = document.createElement("style");
styleEl.textContent = `
  @keyframes blink    { 0%,100%{opacity:1} 50%{opacity:0} }
  @keyframes fadeIn   { from{opacity:0;transform:translateY(6px)} to{opacity:1;transform:translateY(0)} }
  @keyframes spin     { to{transform:rotate(360deg)} }
  @keyframes shimmer  { 0%{background-position:200% center} 100%{background-position:-200% center} }
  .chat-scroll::-webkit-scrollbar { display:none }
  .chat-scroll { scrollbar-width:none; -ms-overflow-style:none }
`;
if (!document.head.querySelector("style[data-chat]")) {
  styleEl.setAttribute("data-chat", "1");
  document.head.appendChild(styleEl);
}

interface ChatProps { config: FrontendConfig }

// Shared bot avatar — dark slate circle with sparkle icon
function BotAvatar({ size = 34 }: { size?: number }) {
  return (
    <div style={{ width:size, height:size, borderRadius:"50%", flexShrink:0,
      background:"linear-gradient(135deg, #1e293b 0%, #334155 100%)",
      display:"flex", alignItems:"center", justifyContent:"center",
      boxShadow:"0 2px 8px rgba(0,0,0,0.22)" }}>
      <Sparkle24Filled style={{ display:"block", fontSize:size * 0.52, color:"white" }} />
    </div>
  );
}

let mid = 0;
const nextId = () => String(++mid);

const STARTER_QUESTIONS = [
  "What health insurance plans are available?",
  "What are the employee benefits?",
  "What is the PTO and leave policy?",
  "Tell me about the workplace safety policies.",
];

type ThinkPhase = "idle" | "thinking" | "streaming";

export function Chat({ config }: ChatProps) {
  const [messages, setMessages]   = useState<ChatMessage[]>([]);
  const [input, setInput]         = useState("");
  const [phase, setPhase]         = useState<ThinkPhase>("idle");
  const [sessionId]               = useState(() => newSessionId());
  const inputRef                  = useRef<HTMLTextAreaElement>(null);
  const bottomRef                 = useRef<HTMLDivElement>(null);
  const abortRef                  = useRef<AbortController | null>(null);

  // Restore browser history
  useEffect(() => {
    if (!config.use_chat_history_cosmos) {
      const prior = loadSession(sessionId);
      if (prior.length > 0) setMessages(prior);
    }
  }, [sessionId, config.use_chat_history_cosmos]);

  // Auto-scroll
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const updateLast = (fn: (m: ChatMessage) => ChatMessage) =>
    setMessages(prev => { const n = [...prev]; n[n.length-1] = fn(n[n.length-1]); return n; });

  const stop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setPhase("idle");
    if (phase === "thinking") {
      // Bot was never added — insert an interrupted placeholder so the user can retry
      setMessages(prev => [
        ...prev,
        { id: nextId(), role: "assistant" as const, content: "", citations: [], thoughts: [],
          isStreaming: false, interrupted: true },
      ]);
    } else {
      // Partial content exists — mark it interrupted in-place
      updateLast(m => ({ ...m, isStreaming: false, interrupted: true }));
    }
    setTimeout(() => inputRef.current?.focus(), 100);
  };

  const retry = (botMessageId: string) => {
    const botIdx = messages.findIndex(m => m.id === botMessageId);
    if (botIdx < 1) return;
    const userMsg = messages[botIdx - 1];
    if (userMsg.role !== "user") return;
    // History = everything before the user message that triggered this response
    const priorHistory = messages
      .slice(0, botIdx - 1)
      .map(m => ({ role: m.role as "user" | "assistant" | "system", content: m.content }));
    // Remove both the user message and the interrupted bot message
    setMessages(prev => prev.slice(0, botIdx - 1));
    // Re-send with explicit history so we don't read stale React state
    send(userMsg.content, priorHistory);
  };

  const send = async (text: string, overrideHistory?: { role: "user" | "assistant" | "system"; content: string }[]) => {
    if (!text.trim() || phase !== "idle") return;
    setInput("");
    setPhase("thinking");

    const user: ChatMessage = { id: nextId(), role: "user", content: text.trim(), citations: [], thoughts: [], isStreaming: false };
    setMessages(prev => [...prev, user]);

    const history = overrideHistory ?? messages.map(m => ({ role: m.role, content: m.content }));
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    // Bot is held here and only inserted into messages on the first visible event
    // so the "Thinking…" animation is the sole indicator until tokens arrive.
    const pendingBot: ChatMessage = { id: nextId(), role: "assistant", content: "", citations: [], thoughts: [], isStreaming: true };
    let botInMessages = false;

    try {
      await chatStream(
        { messages: [...history, { role: "user", content: text.trim() }], session_id: sessionId,
          overrides: { use_semantic_ranker: config.use_semantic_ranker, use_query_rewriting: config.use_query_rewriting } },
        {
          onThoughts: t => { pendingBot.thoughts = t; },
          onDelta: d => {
            setPhase("streaming");
            if (!botInMessages) {
              botInMessages = true;
              pendingBot.content = d;
              setMessages(prev => [...prev, { ...pendingBot }]);
            } else {
              updateLast(m => ({ ...m, content: m.content + d }));
            }
          },
          onCitations: cs => {
            if (!botInMessages) { botInMessages = true; setMessages(prev => [...prev, { ...pendingBot }]); }
            updateLast(m => ({ ...m, citations: cs, isStreaming: false }));
          },
          onUsage: u  => updateLast(m => ({ ...m, usage: u })),
          onError: e  => {
            if (!botInMessages) {
              botInMessages = true;
              setMessages(prev => [...prev, { ...pendingBot, error: e, isStreaming: false }]);
            } else {
              updateLast(m => ({ ...m, error: e, isStreaming: false }));
            }
          },
        },
        ctrl.signal,
      );
    } catch (e: unknown) {
      if ((e as Error).name !== "AbortError") {
        const errMsg = (e as Error).message;
        if (!botInMessages) {
          setMessages(prev => [...prev, { ...pendingBot, error: errMsg, isStreaming: false }]);
        } else {
          updateLast(m => ({ ...m, error: errMsg, isStreaming: false }));
        }
      }
    } finally {
      abortRef.current = null;
      setPhase("idle");
      setMessages(prev => {
        const n = [...prev];
        if (n.length > 0 && n[n.length - 1].role === "assistant")
          n[n.length - 1] = { ...n[n.length - 1], isStreaming: false };
        if (!config.use_chat_history_cosmos) saveSession(sessionId, n);
        return n;
      });
      setTimeout(() => inputRef.current?.focus(), 100);
    }
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); }
  };

  const isWorking = phase !== "idle";

  return (
    <div style={{ display:"flex", flexDirection:"column", height:"100%", background:"#f5f7fa" }}>

      {/* Messages */}
      <div className="chat-scroll" style={{ flex:1, overflowY:"auto", padding:"32px 0 16px" }}>
        <div style={{ maxWidth:760, margin:"0 auto", padding:"0 20px", display:"flex", flexDirection:"column", gap:24 }}>

          {messages.length === 0
            ? <WelcomeScreen onQuestion={send} />
            : messages.map(m => (
                <MessageRow key={m.id} message={m} sessionId={sessionId}
                  onRetry={m.interrupted ? () => retry(m.id) : undefined} />
              ))
          }

          {/* Thinking indicator — spinning ring avatar + shimmer text */}
          {phase === "thinking" && (
            <div style={{ display:"flex", gap:14, alignItems:"center", animation:"fadeIn 0.15s ease", paddingLeft:2 }}>
              {/* Avatar with spinning conic-gradient ring */}
              <div style={{ position:"relative", flexShrink:0, width:40, height:40 }}>
                {/* Spinning ring */}
                <div style={{ position:"absolute", inset:-3, borderRadius:"50%",
                  background:"conic-gradient(from 0deg, #3b82f6 0%, #8b5cf6 40%, transparent 60%)",
                  animation:"spin 1s linear infinite" }} />
                {/* Avatar sits on top */}
                <div style={{ position:"absolute", inset:0, borderRadius:"50%",
                  background:"#f5f7fa", display:"flex", alignItems:"center", justifyContent:"center" }}>
                  <BotAvatar size={34} />
                </div>
              </div>
              {/* Shimmer text — gradient sweep through the word */}
              <span style={{
                fontSize:14, fontStyle:"italic", fontWeight:400,
                background:"linear-gradient(90deg, #94a3b8 0%, #3b82f6 40%, #8b5cf6 60%, #94a3b8 100%)",
                backgroundSize:"200% auto",
                WebkitBackgroundClip:"text",
                WebkitTextFillColor:"transparent",
                backgroundClip:"text",
                animation:"shimmer 2s linear infinite",
              }}>
                Thinking…
              </span>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input */}
      <div style={{ background:tokens.colorNeutralBackground1, borderTop:`1px solid ${tokens.colorNeutralStroke2}`, padding:"16px 20px" }}>
        <div style={{ maxWidth:760, margin:"0 auto" }}>
          <div style={{ display:"flex", gap:10, alignItems:"flex-end",
            background:"#fff", borderRadius:14,
            border:`1.5px solid ${isWorking ? tokens.colorBrandStroke1 : tokens.colorNeutralStroke2}`,
            padding:"10px 10px 10px 18px",
            boxShadow: isWorking ? `0 0 0 3px ${tokens.colorBrandBackground2}` : "0 1px 6px rgba(0,0,0,0.06)",
            transition:"all 0.2s ease" }}>
            <Textarea
              ref={inputRef as React.Ref<HTMLTextAreaElement>}
              style={{ flex:1, background:"transparent", border:"none", resize:"none", minHeight:42, maxHeight:180, fontSize:14 }}
              placeholder="Ask a question about your documents…"
              value={input}
              onChange={(_,d) => setInput(d.value)}
              onKeyDown={onKey}
              disabled={false}
              rows={1}
            />
            {isWorking
              ? <Button appearance="primary" icon={<Stop24Regular />} onClick={stop}
                  style={{ borderRadius:10, minWidth:42, height:42, background:tokens.colorPaletteRedBackground3, border:"none" }}
                  title="Stop generating" />
              : <Button appearance="primary" icon={<Send24Regular />} onClick={() => send(input)}
                  disabled={!input.trim()}
                  style={{ borderRadius:10, minWidth:42, height:42 }} />
            }
          </div>
          <Text size={100} style={{ color:tokens.colorNeutralForeground4, display:"block", textAlign:"center", marginTop:8 }}>
            Enter to send · Shift+Enter for new line{isWorking ? " · Click ■ to stop" : ""}
          </Text>
        </div>
      </div>
    </div>
  );
}

// ── Welcome Screen ────────────────────────────────────────────────────────────

const CAPABILITIES = [
  { icon: "🔍", label: "Hybrid Search" },
  { icon: "🧠", label: "Semantic Ranking" },
  { icon: "📎", label: "Source Citations" },
  { icon: "💬", label: "Multi-turn Chat" },
];

function WelcomeScreen({ onQuestion }: { onQuestion: (q: string) => void }) {
  return (
    <div style={{ display:"flex", flexDirection:"column", alignItems:"center", paddingTop:40, paddingBottom:24 }}>

      {/* Logo with radial glow */}
      <div style={{ position:"relative", marginBottom:28 }}>
        <div style={{ position:"absolute", inset:-20, borderRadius:"50%",
          background:"radial-gradient(circle, rgba(59,130,246,0.18) 0%, rgba(139,92,246,0.08) 50%, transparent 70%)",
          pointerEvents:"none" }} />
        <BotAvatar size={80} />
      </div>

      {/* Headline */}
      <div style={{ fontSize:30, fontWeight:700, letterSpacing:"-0.5px", marginBottom:28,
        color:"#1e293b" }}>
        Document Assistant
      </div>


      {/* Capability pills */}
      <div style={{ display:"flex", flexWrap:"wrap", justifyContent:"center", gap:8, marginBottom:36 }}>
        {CAPABILITIES.map(c => (
          <span key={c.label} style={{ display:"flex", alignItems:"center", gap:5,
            fontSize:12, padding:"5px 13px", borderRadius:20,
            background:"#fff", border:`1px solid ${tokens.colorNeutralStroke2}`,
            color:tokens.colorNeutralForeground2,
            boxShadow:"0 1px 3px rgba(0,0,0,0.06)" }}>
            <span>{c.icon}</span>{c.label}
          </span>
        ))}
      </div>

      {/* Divider with label */}
      <div style={{ display:"flex", alignItems:"center", gap:14, width:"100%", maxWidth:560, marginBottom:16 }}>
        <div style={{ flex:1, height:1, background:tokens.colorNeutralStroke2 }} />
        <span style={{ fontSize:11, fontWeight:600, color:tokens.colorNeutralForeground4,
          textTransform:"uppercase", letterSpacing:1.4, whiteSpace:"nowrap" }}>Try asking</span>
        <div style={{ flex:1, height:1, background:tokens.colorNeutralStroke2 }} />
      </div>

      {/* Starter question cards */}
      <div style={{ display:"grid", gridTemplateColumns:"1fr 1fr", gap:10, maxWidth:560, width:"100%" }}>
        {STARTER_QUESTIONS.map(q => (
          <button key={q} onClick={() => onQuestion(q)}
            style={{ background:"#fff", border:`1px solid ${tokens.colorNeutralStroke2}`,
              borderRadius:12, padding:"14px 18px", textAlign:"left", cursor:"pointer",
              color:tokens.colorNeutralForeground1, fontSize:13, lineHeight:1.55,
              boxShadow:"0 1px 3px rgba(0,0,0,0.05)", transition:"all 0.15s ease",
              display:"flex", alignItems:"flex-start", gap:10 }}
            onMouseEnter={e => {
              const t = e.currentTarget;
              t.style.borderColor = "#2563eb";
              t.style.boxShadow = "0 2px 10px rgba(37,99,235,0.12)";
              t.style.background = "#fafbff";
            }}
            onMouseLeave={e => {
              const t = e.currentTarget;
              t.style.borderColor = tokens.colorNeutralStroke2;
              t.style.boxShadow = "0 1px 3px rgba(0,0,0,0.05)";
              t.style.background = "#fff";
            }}>
            <span style={{ fontSize:15, marginTop:1, flexShrink:0 }}>→</span>
            <span>{q}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Message Row ───────────────────────────────────────────────────────────────

function MessageRow({ message, sessionId, onRetry }: { message: ChatMessage; sessionId: string; onRetry?: () => void }) {
  const isUser = message.role === "user";
  const [showThoughts, setShowThoughts] = useState(false);
  const [feedback, setFeedback]         = useState<"up"|"down"|null>(null);

  const doFeedback = async (r: "up"|"down") => {
    setFeedback(r);
    try { await submitFeedback(sessionId, message.id, r); } catch {}
  };

  const doExport = async () => {
    try {
      const md = await exportConversation(sessionId);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([md], { type:"text/markdown" }));
      a.download = `conversation-${sessionId.slice(0,8)}.md`;
      a.click();
    } catch {}
  };

  if (isUser) return (
    <div style={{ display:"flex", justifyContent:"flex-end", animation:"fadeIn 0.2s ease" }}>
      <div style={{ background:tokens.colorBrandBackground, color:"white",
        borderRadius:"18px 18px 4px 18px", padding:"12px 20px",
        maxWidth:"72%", fontSize:14, lineHeight:1.7 }}>
        {message.content}
      </div>
    </div>
  );

  return (
    <div style={{ display:"flex", gap:12, alignItems:"flex-start", animation:"fadeIn 0.2s ease" }}>
      <div style={{ marginTop:2, flexShrink:0 }}><BotAvatar size={34} /></div>

      <div style={{ flex:1, minWidth:0 }}>
        {/* Only render the bubble when there is something to show */}
        {(message.content || message.isStreaming || message.error) && (
          <div style={{ background:"#fff", border:`1px solid ${tokens.colorNeutralStroke2}`,
            borderRadius:"4px 18px 18px 18px", padding:"16px 20px",
            boxShadow:"0 1px 4px rgba(0,0,0,0.05)" }}>
            {message.isStreaming && !message.content
              ? <span style={{ display:"inline-block", width:2, height:18,
                  background:tokens.colorBrandForeground1, verticalAlign:"middle",
                  animation:"blink 1s step-end infinite" }} />
              : <div style={{ fontSize:14, lineHeight:1.8, color:tokens.colorNeutralForeground1 }}>
                  <MarkdownWithCitations content={message.content} citations={message.citations} />
                </div>
            }
            {message.error && (
              <Text style={{ color:tokens.colorPaletteRedForeground1, display:"block", marginTop:8, fontSize:13 }}>
                ⚠ {message.error}
              </Text>
            )}
          </div>
        )}

        {/* Citations — only show sources actually referenced in the response text */}
        {!message.isStreaming && (() => {
          const cited = new Set<number>();
          message.content.replace(/\[(\d+)\]/g, (_, n) => { cited.add(parseInt(n)); return _; });
          const usedCitations = message.citations.filter((_, i) => cited.has(i + 1));
          return usedCitations.length > 0 ? (
            <div style={{ marginTop:10 }}>
              <Text size={100} style={{ color:tokens.colorNeutralForeground4, display:"block", marginBottom:6 }}>Sources</Text>
              <div style={{ display:"flex", flexWrap:"wrap", gap:8 }}>
                {usedCitations.map((c) => {
                  const originalIndex = message.citations.indexOf(c) + 1;
                  return <CitationChip key={c.id} citation={c} index={originalIndex} />;
                })}
              </div>
            </div>
          ) : null;
        })()}

        {/* Interrupted indicator + retry */}
        {message.interrupted && (
          <div style={{ display:"flex", alignItems:"center", gap:10, marginTop:8 }}>
            <span style={{ fontSize:12, color:tokens.colorNeutralForeground3, fontStyle:"italic" }}>
              Interrupted
            </span>
            {onRetry && (
              <Button size="small" appearance="subtle" icon={<ArrowCounterclockwise24Regular />}
                onClick={onRetry} style={{ color:tokens.colorBrandForeground1 }}>
                Retry
              </Button>
            )}
          </div>
        )}

        {/* Action bar */}
        {!message.isStreaming && !message.interrupted && message.content && (
          <div style={{ display:"flex", gap:2, alignItems:"center", marginTop:8, flexWrap:"wrap" }}>
            <Button size="small" appearance="subtle" icon={<ThumbLike24Regular />}
              style={{ color: feedback==="up" ? tokens.colorBrandForeground1 : tokens.colorNeutralForeground3 }}
              onClick={() => doFeedback("up")} title="Helpful" />
            <Button size="small" appearance="subtle" icon={<ThumbDislike24Regular />}
              style={{ color: feedback==="down" ? tokens.colorPaletteRedForeground1 : tokens.colorNeutralForeground3 }}
              onClick={() => doFeedback("down")} title="Not helpful" />
            {message.thoughts.length > 0 && (
              <Button size="small" appearance="subtle"
                icon={showThoughts ? <ChevronUp20Regular /> : <ChevronDown20Regular />}
                onClick={() => setShowThoughts(v => !v)}>
                {showThoughts ? "Hide" : "Show"} analysis
              </Button>
            )}
            {message.usage && (
              <Text size={100} style={{ color:tokens.colorNeutralForeground4, marginLeft:6 }}>
                {message.usage.total_tokens.toLocaleString()} tokens · ${message.usage.estimated_cost_usd.toFixed(5)}
              </Text>
            )}
            <div style={{ marginLeft:"auto" }}>
              <Button size="small" appearance="subtle" icon={<ArrowDownload24Regular />}
                onClick={doExport} title="Export conversation" />
            </div>
          </div>
        )}

        {showThoughts && (
          <div style={{ marginTop:8, padding:14, background:tokens.colorNeutralBackground2,
            borderRadius:10, border:`1px solid ${tokens.colorNeutralStroke2}` }}>
            {message.thoughts.map((t,i) => (
              <div key={i} style={{ marginBottom: i < message.thoughts.length-1 ? 10 : 0 }}>
                <Text size={200} weight="semibold" block style={{ color:tokens.colorNeutralForeground2 }}>{t.title}</Text>
                <Text size={200} block style={{ color:tokens.colorNeutralForeground3 }}>{t.description}</Text>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Markdown with inline citation superscripts ────────────────────────────────

function MarkdownWithCitations({ content, citations }: { content: string; citations: Citation[] }) {
  // Replace [n] with a unique placeholder so react-markdown doesn't alter it
  const processed = content.replace(/\[(\d+)\]/g, (_, n) => `%%CITE${n}%%`);

  const renderText = (text: string) => {
    const parts = text.split(/(%%CITE\d+%%)/g);
    return parts.map((part, i) => {
      const match = part.match(/%%CITE(\d+)%%/);
      if (match) {
        const num = parseInt(match[1]);
        const citation = citations[num - 1];
        return (
          <sup key={i}>
            <a href={citation?.url ?? "#"} target="_blank" rel="noopener noreferrer"
              title={citation?.title ?? `Source ${num}`}
              style={{ color:tokens.colorBrandForeground1, textDecoration:"none",
                fontSize:11, fontWeight:700, verticalAlign:"super",
                background:tokens.colorBrandBackground2, borderRadius:3,
                padding:"0 3px", marginLeft:1 }}>
              {num}
            </a>
          </sup>
        );
      }
      return part;
    });
  };

  return (
    <ReactMarkdown
      components={{
        p: ({ children }) => <p style={{ margin:"0 0 10px", lineHeight:1.8, color:tokens.colorNeutralForeground1 }}>{renderChildren(children, renderText)}</p>,
        li: ({ children }) => <li style={{ marginBottom:4, color:tokens.colorNeutralForeground1 }}>{renderChildren(children, renderText)}</li>,
        strong: ({ children }) => <strong style={{ fontWeight:600, color:tokens.colorNeutralForeground1 }}>{children}</strong>,
        h1: ({ children }) => <h1 style={{ fontSize:18, fontWeight:700, margin:"16px 0 8px", color:tokens.colorNeutralForeground1 }}>{children}</h1>,
        h2: ({ children }) => <h2 style={{ fontSize:16, fontWeight:700, margin:"14px 0 6px", color:tokens.colorNeutralForeground1 }}>{children}</h2>,
        h3: ({ children }) => <h3 style={{ fontSize:14, fontWeight:600, margin:"12px 0 4px", color:tokens.colorNeutralForeground1 }}>{children}</h3>,
        ul: ({ children }) => <ul style={{ paddingLeft:20, margin:"6px 0" }}>{children}</ul>,
        ol: ({ children }) => <ol style={{ paddingLeft:20, margin:"6px 0" }}>{children}</ol>,
        code: ({ children }) => <code style={{ background:tokens.colorNeutralBackground3, borderRadius:4, padding:"1px 5px", fontSize:13, color:tokens.colorNeutralForeground1 }}>{children}</code>,
        a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer" style={{ color:tokens.colorBrandForeground1, textDecoration:"underline" }}>{children}</a>,
      }}
    >
      {processed}
    </ReactMarkdown>
  );
}

function renderChildren(
  children: React.ReactNode,
  renderText: (t: string) => React.ReactNode,
): React.ReactNode {
  if (typeof children === "string") return renderText(children);
  if (Array.isArray(children))
    return children.map((c, i) => typeof c === "string" ? <span key={i}>{renderText(c)}</span> : c);
  return children;
}

// ── Citation Chip ─────────────────────────────────────────────────────────────

function CitationChip({ citation, index }: { citation: Citation; index: number }) {
  const badgeColor =
    citation.relevance_pct >= 70 ? tokens.colorPaletteGreenForeground1
    : citation.relevance_pct >= 40 ? tokens.colorPaletteMarigoldForeground1
    : tokens.colorNeutralForeground3;

  return (
    <a href={citation.url} target="_blank" rel="noopener noreferrer" style={{ textDecoration:"none" }}>
      <div style={{ display:"flex", alignItems:"center", gap:6, background:"#fff",
        border:`1px solid ${tokens.colorNeutralStroke2}`, borderRadius:8, padding:"5px 10px",
        cursor:"pointer", fontSize:12, color:tokens.colorNeutralForeground1,
        boxShadow:"0 1px 3px rgba(0,0,0,0.04)", transition:"all 0.15s" }}
        onMouseEnter={e => { (e.currentTarget as HTMLElement).style.borderColor = tokens.colorBrandStroke1; }}
        onMouseLeave={e => { (e.currentTarget as HTMLElement).style.borderColor = tokens.colorNeutralStroke2; }}>
        <span style={{ color:tokens.colorBrandForeground1, fontWeight:700, fontSize:11 }}>[{index}]</span>
        <DocumentText24Regular style={{ fontSize:12, color:tokens.colorNeutralForeground3 }} />
        <span style={{ maxWidth:130, overflow:"hidden", textOverflow:"ellipsis", whiteSpace:"nowrap" }}>
          {citation.title}
        </span>
        {citation.relevance_pct > 0 && (
          <Badge appearance="tint" size="small" style={{ color:badgeColor, fontSize:10, padding:"0 4px" }}>
            {citation.relevance_pct}%
          </Badge>
        )}
      </div>
    </a>
  );
}
