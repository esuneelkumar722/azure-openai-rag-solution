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
}

// Discriminated union matching the backend stream chunk types
export type StreamChunk =
  | { type: "thoughts"; thoughts: ThoughtStep[] }
  | { type: "delta"; content: string }
  | { type: "citations"; citations: Citation[] }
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
  // Populated from /auth_setup when use_authentication=true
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
  error?: string;
}
