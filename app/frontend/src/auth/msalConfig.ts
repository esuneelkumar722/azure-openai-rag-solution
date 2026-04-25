import type { Configuration, RedirectRequest } from "@azure/msal-browser";

/**
 * MSAL configuration — populated at runtime from /auth_setup.
 * We export factory functions so the config is built after we know
 * the tenant/client IDs (which come from the backend).
 */
export function buildMsalConfig(clientAppId: string, tenantId: string): Configuration {
  return {
    auth: {
      clientId: clientAppId,
      authority: `https://login.microsoftonline.com/${tenantId}`,
      redirectUri: window.location.origin,
    },
    cache: {
      cacheLocation: "sessionStorage",
      storeAuthStateInCookie: false,
    },
  };
}

export function buildLoginRequest(scope: string): RedirectRequest {
  return { scopes: [scope] };
}
