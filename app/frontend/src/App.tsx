import { useEffect, useState } from "react";
import {
  InteractionRequiredAuthError,
  PublicClientApplication,
} from "@azure/msal-browser";
import { MsalProvider } from "@azure/msal-react";
import {
  FluentProvider,
  Spinner,
  Text,
  tokens,
  webLightTheme,
} from "@fluentui/react-components";
import { getConfig, setTokenProvider } from "./api/api";
import type { FrontendConfig } from "./api/models";
import { buildLoginRequest, buildMsalConfig } from "./auth/msalConfig";
import { LoginButton } from "./components/LoginButton";
import { LanguagePicker } from "./components/LanguagePicker";
import { UploadPanel } from "./components/UploadPanel";
import { I18nProvider, useI18n } from "./i18n/I18nContext";
import { Chat } from "./pages/Chat";

export default function App() {
  const [config, setConfig] = useState<FrontendConfig | null>(null);
  const [msalInstance, setMsalInstance] =
    useState<PublicClientApplication | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        // Fetch /config first — feature flags determine whether to init MSAL
        const cfg = await getConfig();

        // Also fetch /auth_setup to get the MSAL scope (only matters when auth is on)
        if (
          cfg.use_authentication &&
          cfg.azure_client_app_id &&
          cfg.azure_tenant_id
        ) {
          const authResp = await fetch("/v1/auth_setup");
          if (!authResp.ok) {
            throw new Error(`auth_setup returned ${authResp.status}`);
          }
          const authSetup = await authResp.json();
          cfg.scope = authSetup.scope ?? "";

          const pca = new PublicClientApplication(
            buildMsalConfig(cfg.azure_client_app_id, cfg.azure_tenant_id),
          );
          await pca.initialize();

          // Process the redirect response after returning from the AAD login page.
          // Without this call the account is never attached to the MSAL instance,
          // so getAllAccounts() returns empty and the UI stays in a signed-out state.
          const redirectResult = await pca.handleRedirectPromise();
          if (redirectResult?.account) {
            pca.setActiveAccount(redirectResult.account);
          } else if (!pca.getActiveAccount()) {
            const cached = pca.getAllAccounts();
            if (cached.length) pca.setActiveAccount(cached[0]);
          }
          setMsalInstance(pca);

          const loginRequest = buildLoginRequest(cfg.scope ?? "");
          setTokenProvider(async () => {
            if (!loginRequest.scopes.length) return null;
            const account = pca.getActiveAccount() ?? pca.getAllAccounts()[0];
            if (!account) return null;
            try {
              const result = await pca.acquireTokenSilent({
                ...loginRequest,
                account,
              });
              return result.accessToken;
            } catch (err) {
              // Silent acquisition can fail when the refresh token expires or consent
              // is revoked. Fall through to an interactive redirect so the user can
              // re-authenticate rather than being silently stuck without a token.
              if (err instanceof InteractionRequiredAuthError) {
                await pca.acquireTokenRedirect({ ...loginRequest, account });
              }
              return null;
            }
          });
        }

        setConfig(cfg);
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to connect to backend",
        );
      }
    })();
  }, []);

  const body = (
    <FluentProvider
      theme={webLightTheme}
      style={{ height: "100vh", display: "flex", flexDirection: "column" }}
    >
      <I18nProvider>
        <Shell config={config} error={error} msalInstance={msalInstance} />
      </I18nProvider>
    </FluentProvider>
  );

  // Wrap in MsalProvider only when authentication is active
  if (config?.use_authentication && msalInstance) {
    return <MsalProvider instance={msalInstance}>{body}</MsalProvider>;
  }
  return body;
}

/**
 * Inner shell rendered inside the I18nProvider so child components can call useI18n().
 * Keeping it separate avoids prop-drilling the translator and keeps App.tsx focused
 * on async bootstrap concerns (config load + MSAL init).
 */
interface ShellProps {
  config: FrontendConfig | null;
  error: string | null;
  msalInstance: PublicClientApplication | null;
}

function Shell({ config, error, msalInstance }: ShellProps) {
  const { t } = useI18n();

  return (
    <>
      {/* Header */}
      <header
        style={{
          padding: "0 20px",
          minHeight: 52,
          borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
          backgroundColor: tokens.colorNeutralBackground1,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
          boxShadow: "0 1px 4px rgba(0,0,0,0.06)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 16,
            flexWrap: "wrap",
          }}
        >
          <Text
            size={400}
            weight="semibold"
            style={{ letterSpacing: "-0.2px" }}
          >
            {t("header.title")}
          </Text>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {/* Upload — gated by feature flag */}
          {config?.use_user_upload && <UploadPanel />}

          {/* Language picker — gated by feature flag */}
          {config?.use_language_picker && <LanguagePicker />}

          {/* Auth — gated by feature flag */}
          {config?.use_authentication && msalInstance && (
            <LoginButton scope={config.scope ?? ""} />
          )}
        </div>
      </header>

      {/* Body */}
      <div
        style={{
          flex: 1,
          overflowY: "hidden",
          display: "flex",
          flexDirection: "column",
        }}
      >
        {error && (
          <div style={{ padding: 24, textAlign: "center" }}>
            <Text style={{ color: tokens.colorPaletteRedForeground1 }}>
              {error}
            </Text>
          </div>
        )}
        {!config && !error && (
          <div
            style={{
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
              flex: 1,
            }}
          >
            <Spinner label="Connecting to backend..." />
          </div>
        )}
        {config && <Chat config={config} />}
      </div>
    </>
  );
}
