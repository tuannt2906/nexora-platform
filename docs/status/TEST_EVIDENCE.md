# Test evidence

This file lists only what was actually executed; update it with every milestone.

- **Local run (2026-12-05):** Windows 11 workstation, Python 3.11.9, Node 24, **no Docker daemon, no Helm, no
  PostgreSQL**. `python tools/nx.py check` → `passed=35 failed=0 skipped=3`.
- **CI run:** GitHub Actions on `main`, commit `5f928f4` (2026-12-05), Ubuntu 24.04 runners: Backend CI,
  Frontend CI, Integration tests, Validate configuration, Security (incl. CodeQL), Container images and Stack
  smoke test were all **green on the first push** of this milestone. History:
  <https://github.com/tuannt2906/nexora-platform/actions>.

## 1. Executed locally (results observed)

| Check | Command | Result |
|---|---|---|
| Python lint / format | ruff check, ruff format --check | pass |
| Web lint / format | eslint `--max-warnings 0`, prettier `--check` | pass |
| Python types | mypy `--strict` | pass |
| Web types | `tsc --noEmit` | pass |
| Python unit tests | `pytest -m "not contract and not integration"` | **351 passed** (control plane, core, modules, SDK, tools incl. 43 deploy-script tests) |
| Python contract tests | `pytest -m contract` | **61 passed** (OpenAPI snapshot, SDK↔API, adapter ports, module ports) |
| Python coverage gate | unit+contract, `fail_under=85` | **98%** (3109 statements, 39 missed) |
| Web tests | vitest | **94 passed**; lines 98.85%, branches 93.81% (thresholds 80/70) |
| Generated web types in sync | `npm run gen:api:check` | pass |
| Architecture boundaries | `lint-imports` | 4 contracts kept |
| Repo + deploy policy | `check:repo-policy`, `check:deploy` | pass |
| Compose config / Kustomize | `docker compose config -q`, `kubectl kustomize` (+ hardening policy) | pass |
| YAML / workflows / shell | yamllint `--strict`, actionlint (+shellcheck), shellcheck on the ops scripts | pass |
| Build | wheels ×4, `vite build` | pass |
| Security | bandit, pip-audit, npm audit (0 runtime vulnerabilities), detect-secrets (all findings reviewed line by line: fixtures, placeholders, key names) | pass |
| Migrations | upgrade 0001→head keeps existing rows; downgrade to 0001 and forward again; models↔migrations drift | pass (SQLite) |
| Security behaviour (unit) | scrypt hashing and malformed hashes, constant-cost unknown-user login, lockout and recovery, token hashing (plaintext never stored), expiry/revocation, last-admin protection, password change ends other sessions, bootstrap idempotence, 4 roles × 13 endpoints matrix, default-deny PDP, denial auditing | pass |
| Job lifecycle (unit) | success, cancel (queued and running), failure isolation, timeout, attempts/requeue, retry link, stale reaping, heartbeat ownership, lost claim race retry, embedded worker through the app | pass |
| Operations scripts without Docker | backup/restore/upgrade against a fake `docker` shim: ordering, rollback after migrate/up/smoke/pull failure, exit 2 when rollback fails, refusal without `--yes`, no overwrite, checksum mismatch, retention, no secret in any command line; a mutation check proved the `--yes` guard is tested | pass (43 tests) |
| Break-glass CLI | reset password / unlock / create-admin from stdin or env, audited as `cli` | pass |
| CI strictness | `CI=true` with PostgreSQL/Helm absent | **fails** (never a silent skip) |

## 2. Executed in GitHub Actions (observed green on `5f928f4`)

| Check | Workflow | What it proved |
|---|---|---|
| Lint, types, unit + contract tests, coverage gate, wheels | Backend CI | the pinned lock installs and passes on **Linux** |
| Lint, types, tests, build | Frontend CI | `npm ci` from the lockfile; generated types in sync |
| PostgreSQL integration (4 tests) | Integration tests | migrations on **real PostgreSQL 16**; 0001→head upgrade preserving data and downgrade; **8 concurrent workers claim 40 jobs exactly once**; job lifecycle against PostgreSQL |
| `helm lint/template`, compose, kustomize | Validate configuration | the chart renders with real Helm for the new secrets/worker settings |
| Image build, Trivy (fixable HIGH/CRITICAL fail), SBOM, IaC scan | Container images | both images build and are clean at scan time |
| Compose stack, **login + job round trip + logout smoke** | Stack smoke test | PostgreSQL → migration → API with embedded worker → web tier; the job is executed by the worker; logout revokes the session |
| **Backup/restore drill** | Stack smoke test | data created through the API, `backup.sh`, the project's database volume destroyed, `restore.sh --yes`, connection + asset + audit events + login verified through the API again |
| **Tampered-dump refusal** | Stack smoke test | `restore.sh` rejects a modified dump and leaves the running database untouched |
| **Upgrade and rollback drill** | Stack smoke test | `upgrade.sh ci-b` succeeds and the running tag is `ci-b`; `upgrade.sh` to a tag that cannot start exits non-zero and the stack is back on `ci-b` and healthy |
| bandit, pip-audit, npm audit, detect-secrets, CodeQL | Security | no findings |

Caveat on the drills: CI builds both tags from the **same source**, so they prove the mechanism (backup,
destroy, restore, tag switch, automatic rollback), not a real schema change between two releases. The
schema-upgrade path is covered separately by the 0001→head tests on SQLite and PostgreSQL.

## 3. Written but never executed

| Item | Why |
|---|---|
| `release.yml` (tag → gates → publish SHA-tagged images, SBOMs, chart, manifests, GitHub Release) | runs only on a version tag; **no tag has been created** |
| `deploy.yml` (SSH deployment with approval, `upgrade.sh`, remote smoke) | needs a server and GitHub environments |
| Image signing (cosign, opt-in) | needs `NEXORA_SIGN_IMAGES=true` |
| Kubernetes / Helm install on a real cluster, ExternalSecret reconciliation | no cluster |
| Scheduled backups (systemd timer / cron), off-site copy, restore of production-sized data | no server; the procedures are documented, the timers never ran |
| TLS reverse proxy, firewalling, edge rate limit on `/auth/login`, `/metrics` restriction on a real server | no server |

## 4. Not implemented / never exercised

- Any adapter against a **live engine**; any data path (ingestion, CDC, jobs on Spark/Flink, Iceberg, queries).
- OIDC single sign-on.
- Browser/e2e tests of the web console against the real API: the web tests use an in-memory fake of the API
  (compatibility rests on the generated types and the CI smoke test, which exercises the API but not the UI).
- Load, failure-injection and penetration testing; HA PostgreSQL.
