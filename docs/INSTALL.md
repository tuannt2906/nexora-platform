# Installation guide

Three audiences, three sections: [developer workstation](#1-developer-workstation),
[server with Docker Compose](#2-server-docker-compose) and [Kubernetes](#3-kubernetes). A Vietnamese
version is in [INSTALL.vi.md](INSTALL.vi.md).

> **Scope reminder.** NEXORA M0 installs the control plane (API, web console, PostgreSQL). It does **not**
> install Kafka, Flink, Spark, Trino, Iceberg or any other data engine: those run on their own infrastructure and
> are registered in NEXORA as connections. See [PROJECT_STATUS](status/PROJECT_STATUS.md).

## 1. Developer workstation

Requirements: Git, **Python 3.11**, **Node.js ≥ 22** (with npm). Docker and Kubernetes are **not** needed.

```bash
git clone https://github.com/tuannt2906/nexora-platform.git
cd nexora-platform
python tools/nx.py setup      # .venv from the hash-pinned lock + workspace packages + npm ci (apps/web)
python tools/nx.py check      # lint, typecheck, tests, validate, build, security checks
```

On Linux/macOS/CI `make setup` and `make check` are equivalent (`make` is optional). Windows PowerShell and
Linux/macOS use the same `python tools/nx.py <target>` commands. Targets: `lint typecheck test test-unit
test-contract test-integration validate build docker-build security-check openapi-update`.

Optional local tools (CI always runs the corresponding checks): `helm` (chart lint/template), Docker (image
builds), PostgreSQL (`make test-integration`, set `NEXORA_TEST_DATABASE_URL`). When a tool is missing the runner
prints a loud **SKIP**, and with `CI=true` it fails.

### Run the API and the UI locally (light, SQLite)

```bash
# Linux / macOS (Git Bash)
export NEXORA_DATABASE_URL='sqlite+pysqlite:////tmp/nexora-dev.db'      # development only
export NEXORA_BOOTSTRAP_ADMIN_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(24))')"
echo "admin password: $NEXORA_BOOTSTRAP_ADMIN_PASSWORD"     # user name: admin
.venv/bin/python -m nexora_control_plane.migrate
.venv/bin/python -m uvicorn nexora_control_plane.main:app --reload     # http://127.0.0.1:8000/docs
# second terminal
cd apps/web && VITE_DEV_API_TARGET=http://127.0.0.1:8000 npm run dev
```

```powershell
# Windows PowerShell
$env:NEXORA_DATABASE_URL = "sqlite+pysqlite:///$env:TEMP/nexora-dev.db".Replace('\','/')
$env:NEXORA_BOOTSTRAP_ADMIN_PASSWORD = python -c "import secrets; print(secrets.token_urlsafe(24))"
$env:NEXORA_BOOTSTRAP_ADMIN_PASSWORD   # user name: admin
.\.venv\Scripts\python -m nexora_control_plane.migrate
.\.venv\Scripts\python -m uvicorn nexora_control_plane.main:app --reload
# second terminal: cd apps\web; $env:VITE_DEV_API_TARGET="http://127.0.0.1:8000"; npm run dev
```

Open the web URL printed by Vite and sign in as `admin` with the generated password. The
bootstrap password is only used the first time the database has no administrator.

## 2. Server (Docker Compose)

Single-node deployment: PostgreSQL + one-shot migration + control plane + web (nginx). Images are pulled by an
**immutable tag (the full git SHA of a release)**; the repository checkout only provides the compose files.

### Server prerequisites

- Linux x86-64 with **Docker Engine ≥ 24** and the **Compose v2 plugin** (`docker compose version`), `git`,
  `openssl`, `python3` (for the smoke test), outbound HTTPS to `ghcr.io`.
- A firewall that exposes only 80/443 (see TLS below). The web container publishes port **8080** on all
  interfaces by default; do not expose it directly to the internet without TLS.

### 2.1 Get the code at a released commit

```bash
sudo git clone https://github.com/tuannt2906/nexora-platform.git /opt/nexora
cd /opt/nexora
git fetch --tags
git checkout --detach v0.1.0                 # a release tag created by the maintainer
RELEASE_SHA=$(git rev-parse HEAD)            # this exact SHA is the image tag
echo "$RELEASE_SHA"
```

### 2.2 Create the secrets/env file outside the repository

```bash
sudo install -d -m 750 /etc/nexora
sudo cp deploy/compose/.env.example /etc/nexora/nexora.env
sudo chmod 600 /etc/nexora/nexora.env
sudo $EDITOR /etc/nexora/nexora.env
```

Set: `NEXORA_IMAGE_REGISTRY=ghcr.io/tuannt2906/nexora-platform`, `NEXORA_IMAGE_TAG=<RELEASE_SHA>`,
`NEXORA_POSTGRES_PASSWORD=$(openssl rand -hex 24)` and `NEXORA_BOOTSTRAP_ADMIN_PASSWORD=$(openssl rand -hex 16)`
(at least 12 characters). Use only `[A-Za-z0-9_-]` in the Postgres password (it is embedded in a URL). Optional: `NEXORA_WEB_PORT`, `NEXORA_LOG_LEVEL`,
`NEXORA_CORS_ORIGINS`. Never commit this file; it is the only place production secrets live.

### 2.3 Make the images pullable

GitHub Container Registry packages are **private by default**, even for a public repository. After the first
release publishes them, either set both packages (`nexora-platform/control-plane`, `nexora-platform/web`) to
*Public* (GitHub → profile → Packages → package → Package settings → Change visibility), or log in on the server:

```bash
echo "$GHCR_READ_TOKEN" | docker login ghcr.io -u tuannt2906 --password-stdin   # PAT with read:packages
```

### 2.4 Start

```bash
cd /opt/nexora/deploy/compose
docker compose --env-file /etc/nexora/nexora.env pull
docker compose --env-file /etc/nexora/nexora.env up -d --wait
docker compose --env-file /etc/nexora/nexora.env ps
```

`up --wait` returns when PostgreSQL, the migration and the services are healthy (the migration must have
completed successfully before the API starts).

### 2.5 Verify

```bash
cd /opt/nexora
set -a; . /etc/nexora/nexora.env; set +a
python3 tests/smoke/smoke.py --base-url "http://127.0.0.1:${NEXORA_WEB_PORT:-8080}" \
  --username admin --password-env NEXORA_BOOTSTRAP_ADMIN_PASSWORD
```

The smoke test checks liveness, readiness (real JSON through the web tier), that a wrong password and anonymous
access are rejected, `/auth/me`, `/platform`, a **job round trip** (it submits a health-sweep job and waits for
the embedded worker to finish it) and that logout revokes the session (`9/9 smoke checks passed`; `/metrics`
is reported as SKIP because it is not exposed through the web tier — pass `--metrics-url` to check it).

**First login and hardening checklist** (details: [secrets.md](operations/secrets.md)):

1. Open `http://<server>:8080` (or your TLS URL), sign in as `admin` with `NEXORA_BOOTSTRAP_ADMIN_PASSWORD`.
2. *Account* → change the password. The bootstrap values in the env file are only used while the database has
   no administrator, so they are inert afterwards; keep them out of shell history and rotate them.
3. *Administration → Users*: create named users with the least role they need (`viewer`, `operator`,
   `auditor`, `admin`). *Tokens*: create a service token for automation (shown once).
4. If you set `NEXORA_BOOTSTRAP_ADMIN_TOKEN`, revoke the `bootstrap` token once you have your own.
5. Lost every administrator password? Use the break-glass CLI on the server:
   `printf '%s' "$NEW_PASSWORD" | docker compose --env-file /etc/nexora/nexora.env exec -T control-plane python -m nexora_control_plane.cli reset-password <user> --password-stdin`.

### 2.6 TLS and exposure

Terminate TLS in front of the web container with a reverse proxy of your choice (Caddy, nginx, Traefik) proxying
to `127.0.0.1:8080`, and firewall port 8080. `/metrics` is unauthenticated: do not route it publicly.

### 2.7 Upgrade and roll back

```bash
cd /opt/nexora && git fetch --tags && git checkout --detach v0.2.0
sudo deploy/compose/scripts/upgrade.sh "$(git rev-parse HEAD)"
```

`upgrade.sh` takes a verified database backup, switches `NEXORA_IMAGE_TAG` in the env file (keeping a
`.bak-<timestamp>` copy), pulls, runs the migrations, starts the stack and runs the smoke test. **If any step
fails it rolls back to the previous tag automatically** and exits non-zero. Migrations are expand-only, so the
previous application version runs against the new schema ([ADR-0010](adr/0010-database-migrations.md)).
Details: [upgrade-rollback.md](operations/upgrade-rollback.md). The `deploy.yml` workflow automates 2.1-2.5 over
SSH with approval.

### 2.7a Backup and restore

```bash
sudo deploy/compose/scripts/backup.sh --keep 14            # verified custom-format dump + sha256, mode 0600
sudo deploy/compose/scripts/restore.sh --yes /var/backups/nexora/nexora-<timestamp>.dump
```

Schedule `backup.sh` (systemd timer or cron example in [backup-restore.md](operations/backup-restore.md)), copy the
dumps off the server, and rehearse a restore: a backup you never restored is not a backup. Dumps contain
password and token **hashes**: protect them like secrets.

### 2.8 Bootstrap without a release (evaluation only)

Before the first release exists there are no images to pull. For a trial on a server you control you can build
from source (not for production, because it deploys unverified source):

```bash
cd /opt/nexora/deploy/compose
# in the env file: NEXORA_IMAGE_REGISTRY=nexora-local  NEXORA_IMAGE_TAG=bootstrap  + the two secrets
docker compose -f docker-compose.yml -f docker-compose.dev.yml --env-file /etc/nexora/nexora.env up -d --build --wait
```

## 3. Kubernetes

Plain manifests (kustomize) and a Helm chart, both expecting an external or managed PostgreSQL 16 and secrets
from an external secret manager (External Secrets Operator). Prerequisites: cluster ≥ 1.27, an ingress controller
(`ingress-nginx` is assumed by the NetworkPolicy), External Secrets Operator with a `ClusterSecretStore` named
`nexora-secret-store` (or change the name in the ExternalSecret / Helm values) holding the database URL and the bootstrap administrator credentials.

- kustomize: [`deploy/kubernetes/README.md`](../deploy/kubernetes/README.md) — render with the release tag
  (`REPLACE_WITH_RELEASE_SHA` / `REPLACE_WITH_OWNER` are substituted by the release workflow; the release
  attaches ready-to-apply `k8s-staging.yaml` / `k8s-production.yaml`).
- Helm: `helm upgrade --install nexora deploy/helm/nexora -n nexora --create-namespace
  --set image.registry=ghcr.io/tuannt2906/nexora-platform --set image.tag=<RELEASE_SHA>`
  (the chart refuses to render without an image tag or with `latest`; secrets come from the ExternalSecret).

Neither path has been exercised on a real cluster yet; see [TEST_EVIDENCE](status/TEST_EVIDENCE.md).

## 4. Maintainer: first release

1. CI green on `main` (all workflows under *Actions*).
2. `git tag v0.1.0 && git push origin v0.1.0` → `release.yml` re-runs every gate, publishes SHA-tagged images,
   SBOMs, wheels, web bundle, Helm chart and rendered manifests to a GitHub Release.
3. Set the two GHCR packages to Public (or use a read token on servers), then follow section 2.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `set NEXORA_IMAGE_TAG to an immutable release tag` | env file not passed (`--env-file`) or variable empty |
| `pull access denied` / `unauthorized` for ghcr.io | package still private: make it public or `docker login ghcr.io` |
| `migrate` exits non-zero, API never starts | wrong `NEXORA_POSTGRES_PASSWORD` (also after changing it on an existing volume) or unreachable DB: `docker compose logs migrate postgres` |
| API container exits at start: `no administrator exists yet` | first start without `NEXORA_BOOTSTRAP_ADMIN_PASSWORD` (or `_TOKEN`) in the env file |
| API container exits: password/token `must be at least N characters` | bootstrap password < 12 or token < 24 characters |
| `invalid credentials` for the right password | the account is locked after repeated failures (default 15 minutes) or the bootstrap password changed after the administrator already existed: it is only used when no administrator exists; change passwords through the UI/API |
| lost every administrator password | break-glass CLI on the server: `printf '%s' "$NEW_PASSWORD" \| docker compose exec -T control-plane python -m nexora_control_plane.cli reset-password <user> --password-stdin` (also `unlock`, `create-admin`; see docs/operations/secrets.md)
| `/docs` returns 404 | expected when `NEXORA_ENVIRONMENT=production` |
