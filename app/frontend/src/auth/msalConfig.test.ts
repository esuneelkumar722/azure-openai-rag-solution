import { describe, it, expect } from "vitest";
import { buildMsalConfig, buildLoginRequest } from "./msalConfig";

describe("msalConfig", () => {
  describe("buildMsalConfig", () => {
    it("returns correct auth shape", () => {
      const cfg = buildMsalConfig("client-123", "tenant-456");

      expect(cfg.auth.clientId).toBe("client-123");
      expect(cfg.auth.authority).toBe(
        "https://login.microsoftonline.com/tenant-456",
      );
      expect(cfg.auth.redirectUri).toBe(window.location.origin);
    });

    it("uses sessionStorage cache", () => {
      const cfg = buildMsalConfig("c", "t");
      expect(cfg.cache?.cacheLocation).toBe("sessionStorage");
      expect(cfg.cache?.storeAuthStateInCookie).toBe(false);
    });
  });

  describe("buildLoginRequest", () => {
    it("wraps scope in a single-element array", () => {
      const req = buildLoginRequest("api://app-id/access_as_user");
      expect(req.scopes).toEqual(["api://app-id/access_as_user"]);
    });
  });
});
