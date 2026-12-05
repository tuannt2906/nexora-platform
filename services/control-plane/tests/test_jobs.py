"""Job lifecycle: queue semantics, worker execution, cancellation, retries, timeouts, reaping."""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from cp_support import TRINO_BODY
from fastapi.testclient import TestClient

from nexora_control_plane.container import Container
from nexora_control_plane.db import JobRow, now_utc
from nexora_control_plane.job_types import JOB_TYPES, JobContext, JobType
from nexora_control_plane.jobs import JobStatus
from nexora_control_plane.worker import JobWorker
from nexora_core.errors import ConflictError, NotFoundError


def _submit(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/v1/jobs", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def _run_all(container: Container, finished: list[tuple[str, str]] | None = None) -> int:
    sink = finished if finished is not None else []
    worker = JobWorker(container, worker_id="w-test", on_finish=lambda t, s: sink.append((t, s)))

    async def drain() -> int:
        count = 0
        while await worker.run_once():
            count += 1
        return count

    return asyncio.run(drain())


@pytest.fixture
def custom_job_types(monkeypatch: pytest.MonkeyPatch) -> dict[str, JobType]:
    """Register test-only job types without touching the real registry for other tests."""
    registry = dict(JOB_TYPES)
    monkeypatch.setattr("nexora_control_plane.routes.jobs.JOB_TYPES", registry)
    monkeypatch.setattr("nexora_control_plane.worker.JOB_TYPES", registry)
    return registry


def _ok(_payload: dict[str, Any], _container: Container) -> None:
    return None


def test_job_types_are_discoverable(client: TestClient) -> None:
    names = {t["name"] for t in client.get("/api/v1/jobs/types").json()}
    assert names == {"connection.health_check", "connections.health_sweep"}


def test_submit_validation(client: TestClient) -> None:
    assert client.post("/api/v1/jobs", json={"type": "nope"}).status_code == 422
    assert (
        client.post(
            "/api/v1/jobs",
            json={"type": "connection.health_check", "payload": {"connection": "ghost"}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/jobs", json={"type": "connection.health_check", "payload": {"wrong": 1}}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/jobs", json={"type": "connections.health_sweep", "payload": {"x": 1}}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/jobs", json={"type": "connections.health_sweep", "timeout_seconds": 0}
        ).status_code
        == 422
    )


def test_health_check_job_runs_to_success(client: TestClient, container: Container) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    job = _submit(
        client, {"type": "connection.health_check", "payload": {"connection": "trino-main"}}
    )
    assert job["status"] == "queued"
    assert job["requested_by"] == "token:bootstrap"

    finished: list[tuple[str, str]] = []
    assert _run_all(container, finished) == 1
    done = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert done["status"] == "succeeded"
    assert done["result"]["state"] == "healthy"
    assert done["attempts"] == 1
    assert done["started_at"]
    assert done["finished_at"]
    assert finished == [("connection.health_check", "succeeded")]


def test_sweep_job_reports_every_connection(
    client: TestClient, container: Container, trino_handler: dict[str, Any]
) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    client.post("/api/v1/connections", json={**TRINO_BODY, "name": "trino-two"})
    job = _submit(client, {"type": "connections.health_sweep"})
    trino_handler["fn"] = lambda _r: httpx.Response(200, json={"starting": True})
    _run_all(container)
    result = client.get(f"/api/v1/jobs/{job['id']}").json()["result"]
    assert result["checked"] == 2
    assert result["healthy"] == 0  # both degraded: still a SUCCESSFUL sweep
    assert {r["state"] for r in result["results"]} == {"degraded"}


def test_jobs_run_in_submission_order_and_filters_work(
    client: TestClient, container: Container
) -> None:
    ids = [_submit(client, {"type": "connections.health_sweep"})["id"] for _ in range(3)]
    listing = client.get("/api/v1/jobs").json()
    assert [j["id"] for j in listing] == list(reversed(ids))  # newest first
    assert client.get("/api/v1/jobs", params={"status": "queued"}).headers["x-total-count"] == "3"
    _run_all(container)
    assert client.get("/api/v1/jobs", params={"status": "queued"}).json() == []
    succeeded = client.get(
        "/api/v1/jobs",
        params={"status": "succeeded", "type": "connections.health_sweep", "limit": 2},
    )
    assert len(succeeded.json()) == 2
    assert succeeded.headers["x-total-count"] == "3"
    assert client.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/api/v1/jobs", params={"status": "bogus"}).status_code == 422


def test_cancel_queued_job(client: TestClient, container: Container) -> None:
    job = _submit(client, {"type": "connections.health_sweep"})
    cancelled = client.post(f"/api/v1/jobs/{job['id']}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["finished_at"]
    assert _run_all(container) == 0  # nothing left to run
    assert client.post(f"/api/v1/jobs/{job['id']}/cancel").status_code == 409
    assert (
        client.post("/api/v1/jobs/00000000-0000-0000-0000-000000000000/cancel").status_code == 404
    )


def test_cancel_running_job_at_a_checkpoint(
    client: TestClient, container: Container, custom_job_types: dict[str, JobType]
) -> None:
    async def run(ctx: JobContext) -> dict[str, Any]:
        container.jobs.cancel(ctx.job_id, actor="test")  # request cancellation mid-run
        await ctx.checkpoint()
        return {"never": "reached"}

    custom_job_types["test.cancellable"] = JobType("test.cancellable", "t", _ok, run)
    job = _submit(client, {"type": "test.cancellable"})
    finished: list[tuple[str, str]] = []
    _run_all(container, finished)
    done = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert done["status"] == "cancelled"
    assert done["result"] is None
    assert finished == [("test.cancellable", "cancelled")]


def test_failure_is_recorded_without_killing_the_worker(
    client: TestClient, container: Container, custom_job_types: dict[str, JobType]
) -> None:
    async def boom(_ctx: JobContext) -> dict[str, Any]:
        raise RuntimeError("engine exploded")

    async def fine(_ctx: JobContext) -> dict[str, Any]:
        return {"ok": True}

    custom_job_types["test.boom"] = JobType("test.boom", "t", _ok, boom)
    custom_job_types["test.fine"] = JobType("test.fine", "t", _ok, fine)
    failing = _submit(client, {"type": "test.boom"})
    after = _submit(client, {"type": "test.fine"})
    finished: list[tuple[str, str]] = []
    assert _run_all(container, finished) == 2
    bad = client.get(f"/api/v1/jobs/{failing['id']}").json()
    assert bad["status"] == "failed"
    assert "RuntimeError: engine exploded" in bad["error"]
    assert client.get(f"/api/v1/jobs/{after['id']}").json()["status"] == "succeeded"
    assert ("test.boom", "failed") in finished


def test_timeout_fails_the_job(
    client: TestClient, container: Container, custom_job_types: dict[str, JobType]
) -> None:
    async def slow(_ctx: JobContext) -> dict[str, Any]:
        await asyncio.sleep(30)
        return {}

    custom_job_types["test.slow"] = JobType("test.slow", "t", _ok, slow)
    job = _submit(client, {"type": "test.slow", "timeout_seconds": 1})
    _run_all(container)
    done = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert done["status"] == "failed"
    assert done["error"] == "timed out after 1s"


def test_attempts_requeue_until_exhausted(
    client: TestClient, container: Container, custom_job_types: dict[str, JobType]
) -> None:
    calls = {"n": 0}

    async def flaky(_ctx: JobContext) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("transient")
        return {"attempt": calls["n"]}

    custom_job_types["test.flaky"] = JobType("test.flaky", "t", _ok, flaky)
    job = _submit(client, {"type": "test.flaky", "max_attempts": 3})
    _run_all(container)
    done = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (done["status"], done["attempts"], done["result"]) == ("succeeded", 3, {"attempt": 3})

    always = {"n": 0}

    async def broken(_ctx: JobContext) -> dict[str, Any]:
        always["n"] += 1
        raise ConnectionError("down")

    custom_job_types["test.broken"] = JobType("test.broken", "t", _ok, broken)
    job2 = _submit(client, {"type": "test.broken", "max_attempts": 2})
    _run_all(container)
    done2 = client.get(f"/api/v1/jobs/{job2['id']}").json()
    assert (done2["status"], done2["attempts"], always["n"]) == ("failed", 2, 2)


def test_retry_creates_a_linked_job(
    client: TestClient, container: Container, custom_job_types: dict[str, JobType]
) -> None:
    async def boom(_ctx: JobContext) -> dict[str, Any]:
        raise RuntimeError("nope")

    custom_job_types["test.boom"] = JobType("test.boom", "t", _ok, boom)
    job = _submit(client, {"type": "test.boom"})
    assert client.post(f"/api/v1/jobs/{job['id']}/retry").status_code == 409  # still queued
    _run_all(container)
    retried = client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert retried.status_code == 201
    assert retried.json()["retry_of"] == job["id"]
    assert retried.json()["status"] == "queued"
    assert retried.json()["id"] != job["id"]


def test_unknown_job_type_in_the_queue_fails_cleanly(
    client: TestClient, container: Container
) -> None:
    row = container.jobs.submit(
        job_type="from.a.newer.version", payload={}, requested_by="t", timeout_seconds=5
    )
    _run_all(container)
    done = client.get(f"/api/v1/jobs/{row.id}").json()
    assert done["status"] == "failed"
    assert "unknown job type" in done["error"]


def test_stale_running_jobs_are_reaped(container: Container) -> None:
    requeue = container.jobs.submit(
        job_type="x", payload={}, requested_by="t", timeout_seconds=5, max_attempts=2
    )
    exhausted = container.jobs.submit(
        job_type="x", payload={}, requested_by="t", timeout_seconds=5, max_attempts=1
    )
    claimed = [container.jobs.claim_next("dead-worker") for _ in range(2)]
    assert {c.id for c in claimed if c} == {requeue.id, exhausted.id}
    with container.repository.sessions() as session, session.begin():
        for job_id in (requeue.id, exhausted.id):
            session.get(JobRow, job_id).heartbeat_at = now_utc() - timedelta(hours=1)  # type: ignore[union-attr]
    assert container.jobs.reap_stale(stale_seconds=60) == 2
    assert container.jobs.get(requeue.id).status == JobStatus.QUEUED.value
    assert container.jobs.get(exhausted.id).status == JobStatus.FAILED.value
    assert container.jobs.reap_stale(stale_seconds=60) == 0


def test_heartbeats_keep_a_live_job_from_being_reaped(container: Container) -> None:
    job = container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5)
    claimed = container.jobs.claim_next("w1")
    assert claimed is not None
    assert container.jobs.heartbeat(job.id, "w1") is True
    assert container.jobs.heartbeat(job.id, "someone-else") is False
    assert container.jobs.reap_stale(stale_seconds=60) == 0


def test_only_the_owning_worker_can_finish_a_job(container: Container) -> None:
    job = container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5)
    container.jobs.claim_next("owner")
    assert container.jobs.complete(job.id, "intruder", {"a": 1}) is False
    assert container.jobs.fail(job.id, "intruder", "x") is None
    assert container.jobs.complete(job.id, "owner", {"a": 1}) is True
    assert container.jobs.complete(job.id, "owner", {"a": 2}) is False  # already terminal
    assert container.jobs.get(job.id).result == {"a": 1}


def test_claims_are_unique_and_a_lost_race_is_retried(
    container: Container, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sequential uniqueness here; real multi-connection races run against PostgreSQL in CI."""
    submitted = {
        container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5).id
        for _ in range(4)
    }
    claimed = [container.jobs.claim_next("w") for _ in range(4)]
    assert {job.id for job in claimed if job} == submitted
    assert container.jobs.claim_next("w") is None  # empty queue

    container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5)
    real = container.jobs._try_claim
    attempts: list[int] = []

    def lose_twice(worker_id: str) -> object:
        attempts.append(1)
        return None if len(attempts) < 3 else real(worker_id)  # None = another worker won

    monkeypatch.setattr(container.jobs, "_try_claim", lose_twice)
    assert container.jobs.claim_next("w") is not None
    assert len(attempts) == 3


def test_repository_edge_cases(container: Container) -> None:
    with pytest.raises(NotFoundError):
        container.jobs.get(uuid.uuid4())
    assert container.jobs.counts_by_status() == {}
    container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5)
    assert container.jobs.counts_by_status() == {"queued": 1}
    job = container.jobs.claim_next("w")
    assert job is not None
    container.jobs.complete(job.id, "w", {})
    with pytest.raises(ConflictError):
        container.jobs.cancel(job.id, actor="t")


def test_worker_loop_processes_jobs_until_stopped(client: TestClient, container: Container) -> None:
    job = _submit(client, {"type": "connections.health_sweep"})
    job_id = uuid.UUID(job["id"])

    async def main() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(JobWorker(container).run_forever(stop))
        for _ in range(100):
            if container.jobs.get(job_id).status == "succeeded":
                break
            await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, timeout=5)

    asyncio.run(main())
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "succeeded"
