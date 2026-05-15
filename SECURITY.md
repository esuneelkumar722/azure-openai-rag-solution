# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please report it responsibly.

**Do NOT open a public GitHub issue for security vulnerabilities.**

Instead, please email the maintainers directly at the address listed in the repository contacts, or use GitHub's private vulnerability reporting feature:

1. Go to the **Security** tab of this repository
2. Click **Report a vulnerability**
3. Fill in the details and submit

### What to include

- Description of the vulnerability
- Steps to reproduce
- Potential impact
- Suggested fix (if you have one)

### Response timeline

- **Acknowledgement:** Within 48 hours of report
- **Initial assessment:** Within 5 business days
- **Fix timeline:** Depends on severity — critical issues are prioritized immediately

## Supported Versions

| Version | Supported |
|---------|-----------|
| Latest `main` branch | ✅ Yes |
| Older commits / tags | ❌ Best effort only |

## Security Measures in This Project

This project implements multiple layers of security:

- **Authentication:** Microsoft Entra ID (Azure AD) JWT validation with RS256/JWKS
- **Authorization:** Document-level access control via OData ACL filters (user ID + group claims)
- **Input validation:** Pydantic models with field constraints on all API inputs
- **Prompt injection detection:** 16-pattern regex pre-flight check on all user messages
- **Content safety:** Azure AI Content Safety dual-gate (input screening + output audit)
- **Rate limiting:** Per-user rate limiting (Entra ID `oid` or IP fallback) via slowapi
- **CORS:** Configurable allowed origins (restrictive by default)
- **Infrastructure:** Managed identity authentication to all Azure services (no API keys in code)
- **Container security:** Non-root container user, Trivy vulnerability scanning in CI
- **Dependency auditing:** `pip-audit` runs in the CI pipeline to detect known vulnerabilities
- **SQL injection prevention:** Parameterized Cosmos DB queries
- **OData filter injection prevention:** `odata_quote()` escaping for search filters
- **Secret management:** No secrets in code or environment variables where avoidable — managed identity preferred

## Dependencies

Dependencies are monitored via:
- `pip-audit` in the CI pipeline (Python)
- `npm audit` for frontend dependencies
- Trivy container image scanning before deployment
