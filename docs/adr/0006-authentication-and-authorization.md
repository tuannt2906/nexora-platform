# 0006. Authentication and authorization

Status: Accepted
Date: 2026-12-05 (supersedes the 2026-11-26 proposal that used one shared token)

## Context

The first milestone protected the API with one shared bearer token and no notion of a user. That cannot
express "who did this", cannot revoke one party without rotating everyone, and has no least privilege.

## Decision

**Identity (implemented, milestone M1):**

- **Users** with scrypt-hashed passwords (per-password salt; minimum 12 characters). Login returns an
  opaque **session token** (default 8 h). A login for an unknown user costs the same hashing work as for a
  known one, failures are indistinguishable (`401 invalid credentials`), and consecutive failures lock the
  account (defaults: 5 failures, 15 minutes). Lockouts, failures and successes are audited.
- **Service tokens** for machines: created by an administrator with a role and an optional expiry, shown
  **once**, revocable individually.
- Only the **SHA-256 of a token is stored**; tokens carry 256 bits of randomness. Sessions end on logout,
  expiry, deactivation of the user and password change (other sessions).
- The **last active administrator cannot be demoted or deactivated**.
- First start: `NEXORA_BOOTSTRAP_ADMIN_PASSWORD` (and/or `NEXORA_BOOTSTRAP_ADMIN_TOKEN`) create the first
  administrator **only if none exists**; they are inert afterwards, so rotating or revoking through the API is
  never silently undone. The service refuses to start with no administrator and no bootstrap credential.

**Authorization (implemented):** four roles map to permissions (`viewer`, `operator`, `auditor`, `admin`; see
`authz.py` and the matrix test). Routes declare the permission they need; the decision is made by an
`RbacPolicyDecisionPoint` that implements the governance module's `PolicyDecisionPoint` port, **default deny**.
Denials are audited (`access.denied`). Every mutation records the real subject (`user:<name>` or
`token:<name>`) and the request id.

**Not decided / future:** OIDC single sign-on for humans, per-resource (row-level) policies, rate limiting at
the edge (the account lockout bounds online guessing per account, not per source address — put a rate limit on
`/api/v1/auth/login` in the reverse proxy). OIDC needs its own ADR once an identity provider is chosen.

## Consequences

Credentials live in PostgreSQL, so database backups contain password hashes and token hashes: protect them
like secrets (see `docs/operations/backup-restore.md`). The shared-token mode no longer exists.
