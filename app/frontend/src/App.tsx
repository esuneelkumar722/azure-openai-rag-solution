import { useEffect, useState } from "react";
import { FluentProvider, Spinner, Text, tokens, webLightTheme } from "@fluentui/react-components";
import { getConfig } from "./api/api";
import type { FrontendConfig } from "./api/models";
import { Chat } from "./pages/Chat";

export default function App() {
  const [config, setConfig] = useState<FrontendConfig | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to connect to backend"));
  }, []);

  return (
    <FluentProvider theme={webLightTheme} style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Header */}
      <div
        style={{
          padding: "12px 24px",
          borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
          backgroundColor: tokens.colorNeutralBackground1,
          display: "flex",
          alignItems: "center",
          gap: 12,
        }}
      >
        <Text size={500} weight="semibold">Azure OpenAI RAG Solution</Text>
        {config && (
          <Text size={200} style={{ color: tokens.colorNeutralForeground3 }}>
            {[
              config.use_semantic_ranker && "Semantic Ranker",
              config.use_vectors && "Vector Search",
              config.use_query_rewriting && "Query Rewriting",
            ]
              .filter(Boolean)
              .join(" · ")}
          </Text>
        )}
      </div>

      {/* Body */}
      <div style={{ flex: 1, overflowY: "hidden", display: "flex", flexDirection: "column" }}>
        {error && (
          <div style={{ padding: 24, textAlign: "center" }}>
            <Text style={{ color: tokens.colorPaletteRedForeground1 }}>{error}</Text>
          </div>
        )}
        {!config && !error && (
          <div style={{ display: "flex", justifyContent: "center", alignItems: "center", flex: 1 }}>
            <Spinner label="Connecting to backend..." />
          </div>
        )}
        {config && <Chat config={config} />}
      </div>
    </FluentProvider>
  );
}
