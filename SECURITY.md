# Security Policy

## Deployment Hardening Recommendations

- **Enable Multi-User Authentication Beyond Trusted LANs**: Folio starts with open single-user mode (`FOLIO_AUTH_ENABLED=0`) by default for convenience on private home LANs. Before exposing Folio to shared networks or the public internet, create an admin account under **Settings → Users & Auth** and enable login protection (or set `FOLIO_AUTH_ENABLED=1`), which activates `scrypt` salted password hashes and `HttpOnly; SameSite=Lax` session cookies.
- **Reverse Proxy & TLS**: Always terminate HTTPS behind a reverse proxy (Caddy, Nginx, Traefik) or tunnel over WireGuard / Tailscale when accessing remotely so session cookies and credentials are encrypted in transit.
- **Mount Isolation**: Scope `FOLIO_ALLOWED_ROOTS` and Docker volume mounts strictly to your media directories. Never mount `/`, Docker sockets, or host credential directories into the container, and add `:ro` on volumes if file management actions are not needed.

## Reporting a Vulnerability

If you discover a path-traversal vulnerability, permission bypass, or authentication issue, please avoid disclosing exploit details in public issues. Report it privately via GitHub Private Vulnerability Reporting so it can be verified and patched promptly.
