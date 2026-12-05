# Project status

_Milestones M0 (foundation), M0.5 (GitHub/CI) and M1 (identity, RBAC, catalog, jobs, operations) — published at
<https://github.com/tuannt2906/nexora-platform>. Last updated: 2026-12-05. Evidence for every "done" below is in
[TEST_EVIDENCE.md](TEST_EVIDENCE.md); anything not listed there as executed is not claimed._

## Summary

| Area | State | Notes |
|---|---|---|
| Repository, conventions, ADRs | **done** | 11 ADRs, conventions, CONTRIBUTING, SECURITY |
| Identity and RBAC | **done** | users (scrypt), session + service tokens (hashed, one-time display), lockout, last-admin protection, 4 roles enforced through the governance `PolicyDecisionPoint` (default deny, denials audited), break-glass CLI. **No OIDC SSO yet** |
| Control Plane API | **done (M1 scope)** | auth, users, tokens, connections (incl. update + probes), asset catalog, jobs, audit log (filters + pagination), health/readiness/metrics |
| Job lifecycle | **done** | PostgreSQL queue, embedded worker, heartbeats, timeouts, attempts, cancel, retry, stale-job reaper; **only built-in job types** (connection health check/sweep) — no engine-driving jobs |
| Persistence and migrations | **done** | expand-only migrations 0001→0002 tested on SQLite and real PostgreSQL (upgrade keeps data, downgrade works, models↔migrations drift test) |
| Web console | **done** | login, role-aware navigation, overview, modules, adapters, connections (edit/delete/check job), catalog, jobs, audit, users, tokens, password change — tested against an in-memory API fake, never against a browser |
| Python SDK | **done** | login, tokens, catalog, jobs (`wait_for_job`), connections; every call checked against the OpenAPI snapshot |
| Domain modules (12) | **contracts only** | ports + in-memory fakes + contract tests; no module is backed by a real engine |
| Engine adapters (10) | **probe only** | health probes verified against mocked protocols; none verified against a live engine |
| Quality gates | **done** | `lint`, `typecheck`, `test`, `test-unit`, `test-contract`, `validate`, `build`, `security-check`; the runner re-execs under the project venv |
| CI | **green on GitHub** | backend, frontend, PostgreSQL integration (real concurrency test), validate (real Helm), security + CodeQL, images (build, Trivy, SBOM), end-to-end stack smoke **with backup/restore and upgrade/rollback drills** |
| Deployment assets | **validated in CI, not on a server** | Compose, Kubernetes (kustomize), Helm; backup, restore and upgrade scripts with automatic rollback. No real server or cluster has been used |
| `release.yml`, `deploy.yml` | **never executed** | need a version tag / a server |

## Domain module maturity

| Module | Maturity | Criteria met | unmet | planned | Engines it is meant for |
|---|---|---|---|---|---|
| `ingestion` | contract | 2 | 0 | 1 | spark, airflow |
| `cdc` | contract | 2 | 0 | 1 | kafka-connect, kafka |
| `streaming` | contract | 2 | 0 | 1 | kafka |
| `processing` | contract | 2 | 0 | 1 | flink, spark |
| `lakehouse` | contract | 2 | 0 | 1 | iceberg-rest-catalog, object-store-s3 |
| `query` | contract | 2 | 0 | 1 | trino |
| `orchestration` | contract | 2 | 0 | 1 | airflow |
| `governance` | contract | 2 | 0 | 1 | — |
| `quality` | functional* | 2 | 0 | 1 | — |
| `lineage` | contract | 2 | 0 | 1 | openlineage |
| `observability` | contract | 2 | 0 | 1 | prometheus |
| `ai` | contract | 2 | 0 | 1 | — |

\* `quality` is functional because its rule evaluator is real, fully unit-tested logic that needs no external
engine. It is not yet wired to any dataset source. Every module has one `planned` criterion: verification
against the real engine in CI. The control plane's RBAC and PostgreSQL audit log implement the governance
**ports** in-process; that is why GOV-3 (external policy engine) stays `planned`.

Source of truth: each module's `module.toml`, served live by `GET /api/v1/modules`.

## Engine adapter maturity

All ten adapters (Kafka, Kafka Connect, Flink, Spark, Iceberg REST catalog, S3 object store, Trino, Airflow,
OpenLineage backend, Prometheus) are **`probe`**. Kafka is the weakest: TCP reachability only. Probe paths and
response shapes come from upstream documentation and have **not** been confirmed against live engines.

## What does NOT exist yet (do not assume it works)

- Any data movement or transformation: ingestion, CDC pipelines, Flink/Spark jobs, Iceberg tables, Trino queries.
- Engine-driving job types, scheduled jobs, real lineage emission, scheduled quality runs.
- Observability stack (dashboards, alert rules) and AI extensions beyond port definitions.
- OIDC single sign-on, edge rate limiting (put it on `/api/v1/auth/login` in the reverse proxy), multi-tenancy.
- A deployment on a real server or cluster; restore drills on production-like data; HA PostgreSQL.

## Risks and caveats

1. **Image CVE drift.** Trivy fails the build on fixable HIGH/CRITICAL findings; new CVEs appear without code
   changes, so images must be rebuilt regularly (weekly `security.yml`, Dependabot, release workflow).
2. **Backups contain credential hashes** (password and token hashes): protect dumps like secrets, copy them off
   the server, rehearse restores.
3. **`release.yml` and `deploy.yml` are untested.** The first tag will exercise them; expect small fixes.
4. **GHCR packages are private by default**; after the first release set them to Public (or use a read token).
5. **At-least-once jobs:** a job may run again after a worker crash, so job types must be idempotent (ADR-0011).
6. **Single maintainer**: `CODEOWNERS` lists one owner and branch protection does not require reviews.
7. **Catalog tag filter** runs in Python (portable JSON); fine for thousands of assets, to be revisited beyond that.

## Next

First release tag (needs the owner's decision), first server deployment (M2: TLS, scheduled backups, a real
restore drill), then live-engine integration (M3). See [roadmap.md](../roadmap.md).
