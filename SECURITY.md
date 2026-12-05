# Security policy

## Reporting a vulnerability

Do not open a public issue. Use GitHub private vulnerability reporting:
**Security → Report a vulnerability** on <https://github.com/tuannt2906/nexora-platform>.
Include the affected version/commit, impact and a minimal reproduction. You will get an acknowledgement
as soon as the maintainer can; there is no formal SLA for this project yet.

Only the latest release and `main` receive security fixes.

## Scope and current posture

- **Authentication:** users with scrypt-hashed passwords, session tokens and revocable service tokens (only
  token hashes are stored), account lockout, audited logins; **RBAC** with default deny and audited denials
  ([ADR-0006](docs/adr/0006-authentication-and-authorization.md)). OIDC single sign-on is not implemented.
- Put a rate limit on `/api/v1/auth/login` in your reverse proxy: the lockout bounds guessing per account,
  not per source address.
- Connection endpoints are validated against SSRF-sensitive targets (non-HTTP schemes, link-local/metadata
  addresses, credentials in the URL, `probe_path` values that could change the host); private addresses are
  allowed because engines live there.
- `/metrics` is unauthenticated: restrict it at the network layer (the Kubernetes NetworkPolicy only admits the
  web tier and the monitoring namespace).
- Secrets are never stored in the repository or the database in clear text: engine credentials are only
  `secret_ref` pointers, passwords and tokens are stored as hashes. Database backups contain those hashes:
  protect them like secrets.

## Repository settings (recommended for the maintainer)

Branch protection on `main` (required status checks from the PR workflows, no force pushes), secret scanning
with push protection, Dependabot alerts and security updates, private vulnerability reporting, and environment
protection rules (required reviewers) for `staging` and `production`.
