# Frontend Guide

The frontend is a React 18 single-page application served as static files from the FastAPI backend. It communicates with the backend exclusively over the `/v1/*` API, consumes NDJSON streaming responses for chat, and conditionally activates features based on a config payload fetched at startup.

**Technology stack**

| Library | Version | Role |
|---|---|---|
| React | 18 | UI runtime |
| TypeScript | 5 | Static typing |
| Vite | 5 | Dev server + build bundler |
| Fluent UI v9 | `@fluentui/react-components` | Component library (Microsoft design system) |
| MSAL.js | v3 (`@azure/msal-browser`, `@azure/msal-react`) | Microsoft Entra ID authentication |
| react-markdown | 9 | Renders markdown in assistant responses |

---

## Directory Structure

```
app/frontend/src/
├── App.tsx              ← Bootstrap: config fetch, MSAL init, theme, i18n provider
├── main.tsx             ← React root mount
├── api/
│   ├── api.ts           ← All backend calls (chatStream, upload, feedback, speech…)
│   └── models.ts        ← TypeScript interfaces matching backend Pydantic models
├── auth/
│   └── msalConfig.ts    ← buildMsalConfig(), buildLoginRequest()
├── components/
│   ├── FeatureBadges.tsx    ← Status badges (Semantic, Reranker, HyDE, CRAG…)
│   ├── HistoryPanel.tsx     ← Session list from localStorage or Cosmos
│   ├── LanguagePicker.tsx   ← Dropdown + flag chip per language
│   ├── LoginButton.tsx      ← Sign In / avatar / Sign Out toggle
│   ├── SpeakerButton.tsx    ← TTS playback button for assistant messages
│   ├── SpeechInput.tsx      ← Browser speech-to-text input for mobile/accessibility
│   └── UploadPanel.tsx      ← Drag-and-drop document upload with progress
├── i18n/
│   ├── I18nContext.tsx      ← Provider, useI18n hook, localStorage persistence
│   └── translations.ts      ← All string keys + translations per LanguageCode
├── pages/
│   └── Chat.tsx             ← Main chat page — all conversation state lives here
└── utils/
    └── sessionHistory.ts    ← localStorage session CRUD (used when Cosmos is off)
```

---

## App Bootstrap Sequence

`App.tsx` runs a single `useEffect` on mount that gates every feature on a config call first:

```
1. GET /v1/config
   └── Returns FrontendConfig: which features are on, Azure client app ID, tenant ID

2. if config.use_authentication AND client app ID and tenant ID are present:
   a. GET /v1/auth_setup       ← fetches the OAuth scope string
   b. new PublicClientApplication(buildMsalConfig(…))
   c. pca.initialize()
   d. pca.handleRedirectPromise()   ← CRITICAL: processes AAD redirect result
      └── sets active account if redirect just completed
      └── falls back to cached accounts if already signed in
   e. setTokenProvider(async () => { … })
      └── stores a closure that calls pca.acquireTokenSilent()
      └── falls back to pca.acquireTokenRedirect() on InteractionRequiredAuthError
      └── stored in module-level variable in api.ts (avoids circular imports)

3. setConfig(cfg) → renders Chat wrapped in MsalProvider
```

**Why `handleRedirectPromise()` must be called:** After the user completes sign-in on the AAD login page, Azure redirects back with a code in the URL. Without calling `handleRedirectPromise()`, MSAL never processes the redirect, `getAllAccounts()` returns empty, and the UI stays locked in a signed-out state even though the login succeeded.

**MsalProvider placement:** The app wraps the component tree in `<MsalProvider>` only when authentication is active. When `use_authentication=false`, there is no `MsalProvider` in the tree at all — this avoids MSAL initialisation overhead for deployments that use no-auth mode.

---

## NDJSON Streaming: How the Chat API is Consumed

The backend returns `Content-Type: application/x-ndjson` — a stream of newline-delimited JSON objects. `api.ts:chatStream()` handles the full stream lifecycle.

### Reading the stream

```
fetch("/v1/chat/stream", { body: JSON.stringify(request), signal })
  └── res.body.getReader()
  └── decoder = new TextDecoder()
  └── buffer = ""

Loop:
  read chunk → decode → append to buffer
  split buffer on "\n"
  last element → remains in buffer (incomplete line)
  all other lines → JSON.parse each → dispatch to callbacks
```

The buffer accumulates partial UTF-8 chunks from the network. Splitting on `"\n"` and keeping the last element handles chunked transfer where a single JSON object may arrive split across multiple network packets.

### Stream chunk types

Each line in the stream is a JSON object with a `type` discriminator. `models.ts` defines the full union:

```typescript
type StreamChunk =
  | { type: "thoughts";   thoughts: ThoughtStep[] }
  | { type: "delta";      content: string }
  | { type: "citations";  citations: Citation[] }
  | { type: "usage";      prompt_tokens: number; completion_tokens: number;
                          total_tokens: number; estimated_cost_usd: number;
                          chunks_retrieved: number }
  | { type: "error";      message: string }
```

| Chunk type | When it arrives | What the UI does |
|---|---|---|
| `thoughts` | First — before any tokens | Stored on `pendingBot`; shown in "Show analysis" panel |
| `delta` | During token streaming | Appended to `message.content`; triggers first render of bot bubble |
| `citations` | After last delta | Sets `message.citations`; clears `isStreaming` flag |
| `usage` | Last (after citations) | Sets `message.usage`; shown in small token count below response |
| `error` | Any time (replaces deltas) | Sets `message.error`; renders red error state in bubble |

**The `pendingBot` pattern:** The bot message object is created *before* the stream starts but is not added to React state until the first `delta` arrives. This means the "Thinking…" animation is the only visible indicator during LLM processing — no empty bot bubble appears. If the stream starts with an `error` chunk before any `delta`, the error message is inserted as the bot message.

---

## ThinkPhase State Machine

`Chat.tsx` tracks the stream lifecycle with a three-state enum:

```
         ┌───────────────────────────────────────────────────────┐
         │ type ThinkPhase = "idle" | "thinking" | "streaming"  │
         └───────────────────────────────────────────────────────┘

 send()        first delta       citations/error/abort
  ──────────>  ──────────────>   ──────────────────────>
  idle         thinking           streaming               idle
               [Thinking…]        [Sparkle spinner]       [Input enabled]
               [Stop button]      [Stop button]
```

- `"idle"` — input is enabled; Send button is active
- `"thinking"` — request sent, no tokens yet; shows pulsing "Thinking…" text with bot avatar; Stop is available
- `"streaming"` — tokens arriving; shows shimmer animation; Stop is available

`stop()` aborts the `AbortController` and transitions to `"idle"`. The behaviour differs based on phase:
- Stopped during `"thinking"` (no content) → inserts an `interrupted: true` bot message as a placeholder so the user can see there was a request and retry
- Stopped during `"streaming"` (partial content) → marks the existing partial message as `interrupted: true` in-place

---

## AbortController Stop and Retry

```typescript
// In send():
const ctrl = new AbortController();
abortRef.current = ctrl;
await chatStream(request, callbacks, ctrl.signal);

// stop():
abortRef.current?.abort();   // triggers AbortError in chatStream's fetch
abortRef.current = null;

// retry(botMessageId):
// 1. Find the user message before the interrupted bot message
// 2. Rebuild priorHistory from everything before that user message
// 3. Remove both user + bot messages from state
// 4. Call send(userMsg.content, priorHistory)  ← exact same context
```

The retry function reconstructs exactly the same conversation history the original request had, ensuring the LLM sees the same context on retry. It does not re-read React state (which may be stale inside async closures) — it uses the history it computed before clearing messages.

---

## Session History

Two backends are used depending on the `use_chat_history_cosmos` flag:

**localStorage (default — `USE_CHAT_HISTORY_COSMOS=false`)**

`utils/sessionHistory.ts` manages a `rag_sessions` key in `localStorage`:

```typescript
// Schema: localStorage["rag_sessions"] = SessionRecord[]
interface SessionRecord {
  session_id: string;     // UUID generated at session start
  title: string;          // first user message, truncated to 60 chars
  messages: ChatMessage[];
  updated_at: number;     // unix timestamp
}
```

Limits: 20 sessions max, 100 messages per session. Oldest sessions are pruned on each write. The `HistoryPanel` reads `loadSessions()` and displays the title + relative time.

**Cosmos DB backend (`USE_CHAT_HISTORY_COSMOS=true`)**

Session state is fetched from the backend on session change. `Chat.tsx` skips the `loadSession` call and instead sends a `session_id` with each chat request; the backend persists messages to Cosmos and returns history on `/v1/history/{session_id}`. The `HistoryPanel` calls `/v1/history` to list sessions.

---

## i18n System

`I18nContext.tsx` provides a simple key-based translation system with localStorage persistence.

```typescript
// Provider wraps the entire app inside FluentProvider
<I18nProvider>
  <Shell … />
</I18nProvider>

// Usage in any component:
const { t, language, setLanguage } = useI18n();
<Text>{t("chat.placeholder")}</Text>
```

**How it works:**
1. On mount, `loadLanguage()` reads `localStorage["rag_language"]`; defaults to `"en"` if absent or invalid
2. `setLanguage(code)` updates React state, persists to `localStorage`, and sets `document.documentElement.lang` for assistive technology
3. `t(key)` looks up the key in the active language dictionary, falls back to English if the key is missing in the selected language
4. The `LanguagePicker` component calls `setLanguage` when the user picks a different language — the whole app re-renders immediately with the new translations

---

## Component Reference

| Component | Feature flag | Purpose |
|---|---|---|
| `FeatureBadges` | Always rendered | Shows which RAG features are active as small coloured badges below the input |
| `HistoryPanel` | Always rendered | Slide-in panel listing previous sessions; switches active session |
| `LanguagePicker` | `use_language_picker` | Dropdown to switch UI language; shown in the toolbar |
| `LoginButton` | `use_authentication` | Shows "Sign In" when unauthenticated; shows avatar + "Sign Out" when signed in |
| `SpeakerButton` | `use_speech_output` | Speaker icon on each assistant message; calls `/v1/speech` and plays the audio |
| `SpeechInput` | `use_speech_input` | Microphone icon in the input area; uses the browser Web Speech API or Azure Cognitive Services |
| `UploadPanel` | `use_user_upload` | Slide-in panel with drag-and-drop upload; calls `/v1/upload`; lists and deletes documents |

---

## API Module (`api/api.ts`)

All backend calls go through `api.ts`. Auth headers are injected automatically via the token provider set during bootstrap.

| Function | Endpoint | When used |
|---|---|---|
| `getConfig()` | `GET /v1/config` | App startup |
| `chatStream(request, callbacks, signal)` | `POST /v1/chat/stream` | Every chat message |
| `uploadDocument(file)` | `POST /v1/upload` | UploadPanel |
| `listDocuments()` | `GET /v1/documents` | UploadPanel on open |
| `deleteDocument(filename)` | `DELETE /v1/documents/{filename}` | UploadPanel delete button |
| `submitFeedback(sessionId, messageId, rating, comment)` | `POST /v1/feedback` | Thumbs up/down |
| `exportConversation(sessionId)` | `GET /v1/history/{sessionId}/export` | Download button |
| `synthesizeSpeech(text, voice)` | `POST /v1/speech` | SpeakerButton |
| `setTokenProvider(fn)` | — | Called once by App.tsx during MSAL init |

---

## Development Workflow

```bash
# Start the frontend dev server (proxies /v1/* to localhost:8000)
cd app/frontend
npm install --legacy-peer-deps
npm run dev
# → http://localhost:5173

# Type check (no emit)
npx tsc --noEmit

# Run frontend unit tests
npm test

# Build for production (output to dist/)
npm run build
```

The Vite config (`vite.config.ts`) proxies all `/v1/*` requests to `http://localhost:8000` during dev so you can run the backend separately. In production the FastAPI app serves the built `dist/` folder directly — no separate static file server is needed.

See [Getting Started](getting-started.md) for how to run the backend alongside the frontend.
