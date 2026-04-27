import { useEffect, useState } from "react";
import { PublicClientApplication } from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import { FluentProvider, Spinner, Text, tokens, webLightTheme } from "@fluentui/react-components";
import { getConfig, setTokenProvider } from "./api/api";
import type { FrontendConfig } from "./api/models";
import { buildLoginRequest, buildMsalConfig } from "./auth/msalConfig";
import { LoginButton } from "./components/LoginButton";
import { Chat } from "./pages/Chat";

export default function App() {
  const [config, setConfig] = useState<FrontendConfig | null>(null);
  const [msalInstance, setMsalInstance] = useState<PublicClientApplication | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        // Fetch /config first — feature flags determine whether to init MSAL
        const cfg = await getConfig();

        // Also fetch /auth_setup to get the MSAL scope (only matters when auth is on)
        if (cfg.use_authentication && cfg.azure_client_app_id && cfg.azure_tenant_id) {
          const authSetup = await fetch("/auth_setup").then((r) => r.json());
          cfg.scope = authSetup.scope ?? "";

          const pca = new PublicClientApplication(
            buildMsalConfig(cfg.azure_client_app_id, cfg.azure_tenant_id)
          );
          await pca.initialize();
          setMsalInstance(pca);

          const loginRequest = buildLoginRequest(cfg.scope ?? "");
          setTokenProvider(async () => {
            const accounts = pca.getAllAccounts();
            if (!accounts.length) return null;
            try {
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

        setConfig(cfg);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to connect to backend");
      }
    })();
  }, []);

  const body = (
    <FluentProvider theme={webLightTheme} style={{ height: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Header */}
      <div style={{
        padding: "0 24px",
        height: 52,
        borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
        backgroundColor: tokens.colorNeutralBackground1,
        display: "flex", alignItems: "center", justifyContent: "space-between",
        boxShadow: "0 1px 4px rgba(0,0,0,0.06)",
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Text size={400} weight="semibold" style={{ letterSpacing: "-0.2px" }}>
            Document Assistant
          </Text>
          {config && (
            <div style={{ display: "flex", gap: 6 }}>
              {config.use_semantic_ranker && (
                <span style={{ fontSize: 11, padding: "2px 8px", borderRadius: 10,
                  background: tokens.colorBrandBackground2, color: tokens.colorBrandForeground1 }}>
                  Semantic
                </span>
              )}
              {config.use_vectors && (
                <span style={{ fontSize: 11, padding: "2px 8px", borderRadius: 10,
                  background: tokens.colorNeutralBackground3, color: tokens.colorNeutralForeground2 }}>
                  Vector
                </span>
              )}
            </div>
          )}
        </div>
        {config?.use_authentication && msalInstance && (
          <LoginButton scope={config.scope ?? ""} />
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

  // Wrap in MsalProvider only when authentication is active
  if (config?.use_authentication && msalInstance) {
    return <MsalProvider instance={msalInstance}>{body}</MsalProvider>;
  }
  return body;
}
