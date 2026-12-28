# Difflore Security Review Report

## 1. Security Architecture Summary

Difflore enforces defense-in-depth across network, identity, tenant isolation, tool execution, and secret hygiene:

- **TLS & Security Headers (`docker/Caddyfile`):** Production traffic terminates TLS at Caddy with `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy`. Database, Redis, and Qdrant ports are not published in `docker-compose.prod.yml`.
- **Authentication & Workspace RBAC (`src/difflore/core/auth.py`):** HMAC-SHA256 signed bearer tokens (`AUTH_ENABLED=true` in production) with workspace membership checks (`viewer`, `member`, `admin`, `owner`) preventing cross-tenant access (`403 Forbidden`).
- **Multi-Scope Rate Limiting (`src/difflore/api/middleware.py`):** Fixed-window Redis rate limiting per IP, per authenticated user, and per workspace (`X-Workspace-ID`, path, or query).
- **Untrusted Input & Prompt Injection Isolation:** Repository code, error logs, and external content are treated as untrusted data. Read-only `/ask` cannot invoke mutating tools; `/pr` and `/docs` require explicit persisted `ActionApproval` before workspace mutation or PR creation.
- **Path Traversal & Command Injection Controls:** Repository and artifact paths are canonicalized and confined to workspace/artifact roots; Git clone URLs and branch/command inputs reject shell metacharacters and disallowed schemes.
- **Secret Hygiene (`src/difflore/core/logging.py`):** `redact_secrets` masks GitHub tokens, API keys, Bearer headers, and URL credentials in logs, job errors, and `AuditEvent` records. Docker secrets (`/run/secrets/*` or `*_FILE`) are supported in `Settings`.

## 2. Security Verification Coverage

Automated security tests in `tests/unit/test_security_hardening.py` verify:
1. **Prompt injection:** Embedded instruction overrides in retrieved chunks/logs do not trigger mutating tools or bypass approval gates.
2. **Path traversal:** `../` and absolute path escapes in `LocalArtifactStorage` and repository path filters are rejected.
3. **Secret leakage:** `redact_secrets` strips GitHub PATs, `sk-*` keys, Bearer tokens, and basic-auth URLs; `.env.example` contains placeholders only.
4. **Command injection:** Shell metacharacters in clone URLs and branch/test inputs are rejected.
5. **Cross-tenant access:** Authenticated users in Workspace A receive `403 Forbidden` when accessing Workspace B repositories, exports, or usage/audit endpoints.
