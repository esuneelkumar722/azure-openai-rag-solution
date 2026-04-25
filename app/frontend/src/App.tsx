import { useEffect, useState } from "react";
import { FluentProvider, Spinner, Text, tokens, webLightTheme } from "@fluentui/react-components";
import { getConfig, setTokenProvider } from "./api/api";
import type { FrontendConfig } from "./api/models";
import { Chat } from "./pages/Chat";

// MSAL imports are loaded lazily — only when authentication is enabled.
// This avoids bundling the MSAL library when it's not needed.
let _MsalProvider: React.ComponentType<{ instance: unknown; children: React.ReactNode }> | null = null;
let _PublicClientApplication: unknown = null;

export default function App() {
  const [config, setConfig] = useState<FrontendConfig | null>(null);
  const [msalInstance, setMsalInstance] = useState<unknown>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getConfig()
      .then(async (cfg) => {
        setConfig(cfg);

        if (cfg.use_authentication && cfg.azure_client_app_id && cfg.azure_tenant_id) {
          // Dynamically import MSAL only when auth is enabled
          const { PublicClientApplication } = await import("@azure/msal-browser");
          const { MsalProvider, useMsal } = await import("@azure/msal-react");
          const { buildMsalConfig, buildLoginRequest } = await import("./auth/msalConfig");

          _MsalProvider = MsalProvider as typeof _MsalProvider;
          _PublicClientApplication = PublicClientApplication;

          const pca = new PublicClientApplication(
            buildMsalConfig(cfg.azure_client_app_id, cfg.azure_tenant_id)
          );
          await pca.initialize();
          setMsalInstance(pca);

          // Wire the token provider so API calls include the Bearer token
          const loginRequest = buildLoginRequest(cfg.scope ?? "");
          setTokenProvider(async () => {
            try {
              const accounts = pca.getAllAccounts();
              if (accounts.length === 0) return null;
              const result = await pca.acquireTokenSilent({
                ...loginRequest,
                account: accounts[0],
              });
              return result.accessToken;
            } catch {
              return null;
            }
          });
        }
      })
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : "Failed to connect to backend")
      );
  }, []);

  const content = (
    <FluentProvider theme={webLightTheme} style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Header */}
      <div
        style={{
          padding: "12px 24px",
          borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
          backgroundColor: tokens.colorNeutralBackground1,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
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
        {/* Login button rendered when auth is enabled and MSAL is ready */}
        {config?.use_authentication && msalInstance && _MsalProvider && (
          <AuthButton scope={config.scope ?? ""} />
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

  // Wrap in MsalProvider only when auth is active
  if (config?.use_authentication && msalInstance && _MsalProvider) {
    const Provider = _MsalProvider;
    return <Provider instance={msalInstance}>{content}</Provider>;
  }
  return content;
}

// Lazy component so useMsal() only runs inside MsalProvider
function AuthButton({ scope }: { scope: string }) {
  const { LoginButton } = require("./components/LoginButton");
  return <LoginButton scope={scope} />;
}
