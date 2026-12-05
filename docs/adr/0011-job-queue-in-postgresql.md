# 0011. Job queue in PostgreSQL with an embedded worker

Status: Accepted
Date: 2026-12-05

## Context

The control plane must run work that outlives a request (probes now, engine jobs later) with a visible
lifecycle, cancellation and retries — without adding a message broker to a deployment that today needs only
PostgreSQL.

## Decision

- Jobs are rows in `jobs` (`queued → running → succeeded | failed | cancelled`). Every transition is one
  conditional `UPDATE ... WHERE status = <expected>` (compare-and-set), so several API replicas can run workers
  against the same database without double execution and without dialect-specific locking. The unit tests run
  on SQLite; a CI integration test runs eight concurrent workers against real PostgreSQL.
- The worker runs **inside the API process** (`NEXORA_WORKER_ENABLED`, default on). It claims the oldest queued
  job, heartbeats while running, enforces a per-job timeout and records result or error. A job that fails is
  requeued while `attempts < max_attempts`.
- A **reaper** (run by every worker) handles jobs whose worker died: no heartbeat for
  `NEXORA_JOB_STALE_SECONDS` → requeue if attempts remain, else fail.
- **Cancellation** is immediate for queued jobs and cooperative for running ones (the runner checks at
  checkpoints). Retrying a failed or cancelled job creates a new linked job.
- Job types are registered in code with a submit-time payload validator (bad payloads are rejected with 422).
  Built-in: `connection.health_check`, `connections.health_sweep`. Engine-driving types (Spark, Flink, ...)
  plug into the same registry when their adapters become functional (roadmap M3+).

## Consequences

At-least-once execution: a job may run again after a worker crash, so job types must be idempotent. Throughput
is bounded by one claim query per poll interval per replica — fine for orchestration, not for high-rate
messaging. If that limit is reached the queue can be swapped behind `JobRepository` without changing the API.
