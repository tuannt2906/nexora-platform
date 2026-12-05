# Runbook: deployment smoke test

Run after **every** deployment, upgrade, rollback and restore. Source: `tests/smoke/smoke.py`
(Python standard library only, so it runs on any server with Python 3.11+). `upgrade.sh` runs it
for you and rolls back when it fails.

Login mode (the password comes from an environment variable, never from argv):

```bash
export NEXORA_BOOTSTRAP_ADMIN_PASSWORD=...     # from your secret manager
python tests/smoke/smoke.py --base-url https://nexora.example.com \
  --username admin --password-env NEXORA_BOOTSTRAP_ADMIN_PASSWORD --wait-seconds 90
```

Token mode (an `operator` or `admin` service token; use this once the bootstrap password was rotated):

```bash
export NEXORA_SMOKE_TOKEN=nxt_...
python tests/smoke/smoke.py --base-url https://nexora.example.com --token-env NEXORA_SMOKE_TOKEN
```

Options: `--wait-seconds N` (wait for `/readyz` first), `--job-wait-seconds N` (budget of the job
round trip, default 30), `--metrics-url URL` (see below).
Exit code `0` = all checks passed, `1` = at least one failed, `2` = usage/config error.

## What it checks

| Check | Proves | If it fails |
|-------|--------|-------------|
| `GET /healthz` -> 200 | the **web tier** (nginx) is up and reachable through the proxy/ingress/TLS path; it is answered by nginx itself and does not touch the API | check containers/pods, ingress, TLS, DNS |
| `GET /readyz` -> 200 `{"status":"ready"}` | the request reached the API through the web tier and the API can reach PostgreSQL (an HTML answer is a failure: it means the route is not proxied) | check `NEXORA_DATABASE_URL`, DB reachability, NetworkPolicy egress 5432, migrations ran |
| login with a **wrong password** -> 401 *(login mode)* | authentication refuses bad credentials | **stop and escalate**: the API may accept any password |
| `GET /api/v1/platform` **without** credentials -> 401 | authentication is actually enforced | **stop and escalate**: the API may be open |
| login as the given user -> 200 + token *(login mode)* | the user exists, the password is right, sessions work | wrong/rotated bootstrap password (use token mode), account locked (wait `NEXORA_LOGIN_LOCKOUT_MINUTES`), bootstrap never ran (`docker compose logs control-plane`) |
| `GET /api/v1/auth/me` -> subject and role | the token resolves to a principal | token revoked/expired |
| `GET /api/v1/platform` **with** credentials -> 200 JSON with `version` | the API and the response contract agree | proxy/auth misconfiguration |
| **job round trip**: `POST /api/v1/jobs` (`connections.health_sweep`) then poll `GET /api/v1/jobs/{id}` -> `succeeded` | the DB-backed job queue and the embedded worker work in this deployment | `NEXORA_WORKER_ENABLED` is false, the worker crashed (`docker compose logs control-plane`), database permissions, the role of the credentials lacks `jobs:submit` |
| `--metrics-url` shows Prometheus text *(optional)* | metrics are wired. `/metrics` is deliberately **not** exposed through the web tier, so pass a direct URL (e.g. `kubectl port-forward svc/<api> 8000:8000` -> `http://127.0.0.1:8000/metrics`); without it the check is reported as SKIP | check the API service and that Prometheus can scrape it from the monitoring namespace |
| `POST /api/v1/auth/logout` -> 204, then the same token -> 401 *(login mode)* | sessions are really revocable | **escalate**: tokens survive logout |

Use `--base-url` of the public hostname for a true end-to-end check; use
`kubectl port-forward svc/<web> 8080:80` and `http://127.0.0.1:8080` when validating before
exposing a release. Each run leaves one audit trail (login, job submitted, logout): that is expected.

## What it does NOT prove

A passing smoke test means the deployment is *wired*; it is **not** proof of production
readiness. Separately confirm (and record) before go-live:

- [ ] a backup was taken and a **restore drill** succeeded (`backup-restore.md`);
- [ ] TLS certificate valid and auto-renewing; HSTS as required; `/api/v1/auth/login` rate-limited at the proxy;
- [ ] the bootstrap credentials were rotated/revoked (`secrets.md`, first login checklist);
- [ ] alerts fire (kill a pod/stop the DB in staging and see the page);
- [ ] resource limits are sized from load testing, not from defaults;
- [ ] dependency/container/secret scans of this exact image tag were green in CI;
- [ ] the previous release tag is recorded for rollback, and rollback was rehearsed in staging (`upgrade-rollback.md`);
- [ ] each external engine connection reports a healthy status from `/api/v1/connections/<name>/health`.
