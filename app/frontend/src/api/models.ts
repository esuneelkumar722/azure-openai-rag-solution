export interface Message {
  role: "user" | "assistant" | "system";
  content: string;
}

export interface RAGOverrides {
  retrieval_mode?: "hybrid" | "text" | "vectors";
  use_semantic_ranker?: boolean | null;
  use_query_rewriting?: boolean | null;
  top_k?: number;
  temperature?: number;
}

export interface ChatRequest {
  messages: Message[];
  overrides?: RAGOverrides;
  session_id?: string;
}

export interface ThoughtStep {
  title: string;
  description: string;
}

export interface Citation {
  id: string;
  title: string;
  url: string;
  snippet: string;
  // Relevance percentage (0–100) from the semantic reranker score.
  // Displayed next to each citation so users see which sources matched best.
  relevance_pct: number;
}

// Token usage and cost info emitted as the final stream chunk.
export interface UsageInfo {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;  // GPT-4o pricing: $2.50/1M prompt, $10/1M completion
  chunks_retrieved: number;
}

// Discriminated union matching all backend stream chunk types
export type StreamChunk =
  | { type: "thoughts"; thoughts: ThoughtStep[] }
  | { type: "delta"; content: string }
  | { type: "citations"; citations: Citation[] }
  | { type: "usage"; prompt_tokens: number; completion_tokens: number; total_tokens: number; estimated_cost_usd: number; chunks_retrieved: number }
  | { type: "error"; message: string };

export interface FrontendConfig {
  use_vectors: boolean;
  use_semantic_ranker: boolean;
  use_query_rewriting: boolean;
  use_multimodal: boolean;
  use_speech_input: boolean;
  use_speech_output: boolean;
  use_chat_history_cosmos: boolean;
  use_user_upload: boolean;
  use_authentication: boolean;
  use_language_picker: boolean;
  use_integrated_vectorization: boolean;
  azure_client_app_id: string;
  azure_tenant_id: string;
  scope?: string;
}

// UI-layer message (richer than the API Message)
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  thoughts: ThoughtStep[];
  isStreaming: boolean;
  interrupted?: boolean;
  usage?: UsageInfo;
  error?: string;
}
