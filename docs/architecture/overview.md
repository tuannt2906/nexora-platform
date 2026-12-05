# NEXORA architecture overview

NEXORA is a **control plane for a lakehouse data platform**. It does not move or transform data itself: it
registers engine connections, observes them, submits and tracks work (as modules mature), enforces policy
and records audit and lineage. See [ADR-0009](../adr/0009-data-platform-target-architecture.md) for the
target data platform and [PROJECT_STATUS](../status/PROJECT_STATUS.md) for what actually exists today.

## System context

```mermaid
flowchart LR
  user([Operator / engineer]) --> web[Web UI<br/>React SPA via nginx]
  sdk([Python SDK / scripts]) --> api
  web -- "/api (session token)" --> api[Control Plane API<br/>FastAPI + job worker]
  api --> pg[(PostgreSQL<br/>users, tokens, connections,<br/>catalog, jobs, audit)]
  api -. "adapters (probe today)" .-> engines[[Kafka · Kafka Connect · Flink · Spark<br/>Iceberg REST · S3 · Trino · Airflow<br/>OpenLineage · Prometheus]]
  prom[Prometheus] -- scrapes /metrics --> api
```

Solid arrows exist and are tested. The dotted arrow is health probing only; no engine is driven functionally yet.

## Repository layers

```mermaid
flowchart TB
  cp[services/control-plane<br/>HTTP, persistence, wiring] --> mods[packages/nexora-modules<br/>12 domain modules: ports, fakes, contracts<br/>adapters: engine probes]
  mods --> core[packages/nexora-core<br/>settings, logging, errors, EngineAdapter contract, module descriptor]
  sdk[sdk/python] -. HTTP only .-> cp
  web[apps/web] -. OpenAPI types .-> contracts[contracts/openapi]
  cp -. generates .-> contracts
```

Dependency direction is enforced by `import-linter` (`make validate`). Domain modules are independent of each
other and of the adapters; only the control plane composes them.

## Domain modules

Twelve modules, each with `module.toml` (responsibilities, interfaces, engines, config, acceptance
criteria), a port (`ports.py`), immutable models, an in-memory fake and contract tests:

`ingestion` · `cdc` · `streaming` · `processing` · `lakehouse` · `query` · `orchestration` · `governance` ·
`quality` · `lineage` · `observability` · `ai`

The catalog with live maturity and acceptance progress is served by `GET /api/v1/modules` and shown in the UI.

## Engine adapters

`EngineAdapter` (core) is the single port for third-party engines; implementations live in
`nexora_modules.adapters`. Maturity levels and promotion rules: [ADR-0004](../adr/0004-engine-adapters-and-maturity.md).
Per-engine contracts: [`contracts/adapters/`](../../contracts/adapters).

## Control Plane API (v1)

| Endpoint | Permission |
|---|---|
| `GET /healthz`, `GET /readyz`, `GET /metrics` | none (restrict `/metrics` at the network layer) |
| `POST /api/v1/auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/password` | login is open; the rest need any valid token |
| `GET /api/v1/platform`, `/modules`, `/adapters` | `platform:read` |
| `GET/POST /connections`, `GET/PATCH/DELETE /connections/{name}` | `connections:read` / `connections:write` |
| `GET /connections/{name}/health`, `GET /health/connections` | `connections:probe` |
| `GET/POST /catalog/assets`, `GET/PATCH/DELETE /catalog/assets/{name}` | `catalog:read` / `catalog:write` |
| `GET /jobs`, `/jobs/types`, `/jobs/{id}`; `POST /jobs`, `/jobs/{id}/cancel`, `/jobs/{id}/retry` | `jobs:read` / `jobs:submit` / `jobs:cancel` |
| `GET /audit-events` (filters `actor`, `action`) | `audit:read` |
| `GET/POST /users`, `GET/PATCH /users/{username}` | `users:manage` |
| `GET/POST /tokens`, `DELETE /tokens/{id}` | `tokens:manage` |

Roles: **viewer** (read), **operator** (viewer + connections/catalog write, probes, submit/cancel jobs),
**auditor** (viewer + audit log), **admin** (everything). Authorization is decided by an RBAC policy decision
point behind the governance module's port, default deny ([ADR-0006](../adr/0006-authentication-and-authorization.md)).
List endpoints are paginated (`limit`, `offset`) and return the total in `X-Total-Count`. Jobs run on an
embedded worker backed by a PostgreSQL queue ([ADR-0011](../adr/0011-job-queue-in-postgresql.md)).

Errors use one envelope `{"error": {"code", "message", "details"}}`. The machine-readable contract is
[`contracts/openapi/control-plane.v1.json`](../../contracts/openapi/control-plane.v1.json); CI fails if the
code and the snapshot differ.

## Cross-cutting decisions

Configuration and secrets: [ADR-0008](../adr/0008-configuration-and-secrets.md) · Supply chain:
[ADR-0007](../adr/0007-supply-chain-and-pinning.md) · Migrations: [ADR-0010](../adr/0010-database-migrations.md) ·
Auth: [ADR-0006](../adr/0006-authentication-and-authorization.md).
