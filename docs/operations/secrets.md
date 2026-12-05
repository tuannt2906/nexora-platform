# Secrets management

**Rule: production secrets never enter this repository** (not in code, compose files, manifests,
Helm values, CI logs or issue trackers). The repo only contains *references* to secrets and
`CHANGE_ME` placeholders. `make validate` and `make security-check` fail on literal secrets.

## Inventory

| Secret | Consumer | Format | Where it lives | Lifetime |
|--------|----------|--------|----------------|----------|
| `NEXORA_DATABASE_URL` | control-plane, migrate | `postgresql+psycopg://user:pass@host:5432/db` | secret manager -> Secret `nexora-secrets` | until rotated |
| `NEXORA_BOOTSTRAP_ADMIN_PASSWORD` | control-plane, **first start only** | 12+ characters | secret manager / env file | **inert once an administrator exists**: rotate through the API, then stop providing it |
| `NEXORA_BOOTSTRAP_ADMIN_TOKEN` (optional) | control-plane, **first start only** | 24+ characters | secret manager / env file | imported as an admin service token named `bootstrap`; **revoke it** after creating real tokens |
| `NEXORA_POSTGRES_PASSWORD` | compose Postgres + app | `[A-Za-z0-9_-]` only (embedded in a URL) | env file on the server | until rotated |
| `NEXORA_SMOKE_TOKEN` (optional) | `upgrade.sh` / smoke test | an `operator`/`admin` service token | env file on the server | until revoked |
| registry pull credentials | servers / cluster | token with `read:packages` only | docker login / `imagePullSecrets` | until rotated |

Everything else about identity lives in the **database**, not in configuration: user password
hashes (scrypt), session tokens and service tokens (only their SHA-256 is stored; the plaintext
is shown once at creation). Engine credentials are not stored by the Control Plane either: a
connection stores only a `secret_ref` pointer that a runtime resolver turns into a value.

## How the bootstrap credentials behave

At every start the API checks whether an **active administrator** exists (an admin user, or an
admin service token that is not revoked).

* none exists and a bootstrap password and/or token is configured: it creates them and logs a
  warning (`bootstrap_admin_created`);
* none exists and nothing is configured: the process **refuses to start** with a clear error;
* an administrator exists: the bootstrap values are ignored. Changing the env value afterwards
  does **not** change the password, and revoking the bootstrap token is **not** undone by a
  restart.

Consequence: the value in your env file / secret manager after the first start is not the live
credential any more. Do not rely on it, and do not leave a weak value lying around.

## First login checklist

1. Log in as the bootstrap administrator (UI, or `POST /api/v1/auth/login`).
2. Change the password: UI, or `POST /api/v1/auth/password`
   `{"current_password": "...", "new_password": "...(12+ chars)"}`. This ends your other sessions.
3. Create one named user per human (`POST /api/v1/users`, roles `viewer`, `operator`, `auditor`,
   `admin`) and one **service token per automation** (`POST /api/v1/tokens`, shortest useful role,
   `expires_in_days` set). The plaintext is returned once; store it in your secret manager.
4. Revoke the bootstrap token if one was created: `GET /api/v1/tokens` -> `DELETE /api/v1/tokens/{id}`.
5. Remove `NEXORA_BOOTSTRAP_ADMIN_PASSWORD` / `NEXORA_BOOTSTRAP_ADMIN_TOKEN` from the secret manager
   and from the ExternalSecret / Helm `remoteKeys` (compose: the variable is required by the compose
   file, so keep it set to any 12+ character value, e.g. a fresh random string, and restrict the file
   to mode 0600). On Kubernetes the key may simply be dropped from the ExternalSecret.
6. Put a service token into the compose env file as `NEXORA_SMOKE_TOKEN` so `upgrade.sh` can smoke-test
   after the bootstrap password stopped being valid.

## Kubernetes: External Secrets Operator

1. Install ESO (https://external-secrets.io) and create a `ClusterSecretStore` named
   `nexora-secret-store` for your backend (Vault, AWS Secrets Manager, GCP Secret Manager, Azure
   Key Vault, ...). Authenticate it with workload identity / IRSA where possible, not static keys.
2. Create these entries in the manager: `nexora/<env>/database-url` and
   `nexora/<env>/bootstrap-admin-password` (paths are in `deploy/kubernetes/base/externalsecret.yaml`,
   patched per overlay; Helm: `secrets.externalSecret.remoteKeys.*`; set `bootstrapAdminToken` to a
   path only if you want the optional token).
3. ESO materialises Secret `nexora-secrets` (refresh every hour); API pods read it via `envFrom`.
   The **migration Job gets only `NEXORA_DATABASE_URL`** (via `secretKeyRef`), never the admin credentials.
4. Restrict RBAC: only ESO and the operators of the namespace can read Secrets; the application
   ServiceAccount has no token mounted.

## Docker Compose servers

* The env file lives only on the server **outside the repository** (for example
  `/etc/nexora/nexora.env`), owner root, mode `0600`; `.gitignore` blocks `.env*` in the repo.
* Prefer generating it from your secret manager at deploy time over typing values by hand.
* Generate values with `openssl rand -hex 24` (passwords) and `openssl rand -hex 32` (tokens).
  The scripts (`backup.sh`, `restore.sh`, `upgrade.sh`) read it through `docker compose --env-file`;
  secrets never appear on a command line.

## CI / GitHub

* The release pipeline authenticates to the registry with the workflow `GITHUB_TOKEN`; no
  long-lived registry secret is stored.
* Deployment credentials (SSH key, pinned host key) are stored as **GitHub Environment** secrets
  for `staging` / `production`, with required reviewers on `production`. The application's own
  credentials (admin password, service tokens) are **not** stored in GitHub: the deploy workflow
  smoke-tests on the server using the env file there.
* Secret scanning runs on every pull request. A finding blocks the merge.

## Rotation

| Secret | Procedure | Impact |
|--------|-----------|--------|
| Administrator password | `POST /api/v1/auth/password` (own) or `PATCH /api/v1/users/{name}` `{"new_password": ...}` (admin reset). Both end the user's sessions | the user logs in again |
| Service token | create the new token, switch the client over, `DELETE /api/v1/tokens/{old-id}`; tokens may overlap, so there is no downtime | none if done in this order |
| Compromised user / token | deactivate the user (`PATCH ... {"is_active": false}`, ends its sessions) or revoke the token; check `GET /api/v1/audit-events?actor=user:<name>` | immediate |
| Database password | create the new credential (or `ALTER ROLE ... PASSWORD`), update `database-url`, force-sync, `rollout restart`; compose: edit the env file, change the role password, `up -d` | brief connection errors during restart |
| `NEXORA_POSTGRES_PASSWORD` (compose) | the postgres image only applies it when the data volume is first created: `ALTER ROLE nexora PASSWORD '...'` inside the container, then change the env file and `up -d` | brief connection errors |
| Registry token | issue a new read-only token, update servers/`imagePullSecrets`, revoke the old | none if done in this order |

Login brute force is limited by an account lockout (`NEXORA_LOGIN_MAX_FAILURES` failures lock the
account for `NEXORA_LOGIN_LOCKOUT_MINUTES`); also rate-limit `/api/v1/auth/login` at the reverse
proxy. Rotate **immediately** after any suspected exposure, then: revoke the old value, search
the audit log (`auth.login_failed`, `access.denied`, `token.*`) for use of it, document the incident.

## If a secret is committed by mistake

1. Treat it as compromised: rotate it first (table above). Rewriting git history does not
   un-leak a secret that was pushed.
2. Remove it from the repository and history (`git filter-repo`), force-push only with the
   team's agreement, and invalidate caches/forks where possible.
3. Add or improve the scanning rule that should have caught it.
