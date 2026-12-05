"""Needs a real PostgreSQL. Run in CI (service container) or locally with:

NEXORA_TEST_DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db pytest -m integration
"""

from __future__ import annotations

import asyncio
import os
import threading
import uuid

import pytest
from cp_support import ADMIN_PASSWORD, ADMIN_USER, AUTH, TRINO_BODY, bearer, make_settings
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from nexora_control_plane.app import create_app
from nexora_control_plane.container import Container
from nexora_control_plane.db import Base, create_db_engine
from nexora_control_plane.migrate import downgrade, upgrade
from nexora_control_plane.worker import JobWorker

pytestmark = pytest.mark.integration

URL = os.environ.get("NEXORA_TEST_DATABASE_URL")


@pytest.fixture
def postgres_url() -> str:
    if not URL:
        pytest.skip("NEXORA_TEST_DATABASE_URL not set: Postgres integration tests NOT executed")
    engine = create_db_engine(URL)
    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    engine.dispose()
    return URL


def _app(url: str, **overrides: object) -> FastAPI:
    return create_app(make_settings(database_url=SecretStr(url), **overrides))


def test_migrate_then_serve_on_postgres(postgres_url: str) -> None:
    upgrade(postgres_url)
    with TestClient(_app(postgres_url), headers=AUTH) as client:
        assert client.get("/readyz").status_code == 200
        assert client.post("/api/v1/connections", json=TRINO_BODY).status_code == 201
        assert client.post("/api/v1/connections", json=TRINO_BODY).status_code == 409
        events = client.get("/api/v1/audit-events", params={"action": "connection.created"}).json()
        assert events[0]["actor"] == "token:bootstrap"

        login = TestClient(client.app).post(
            "/api/v1/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
        )
        assert login.status_code == 200
        session = bearer(login.json()["token"])
        assert TestClient(client.app).get("/api/v1/auth/me", headers=session).status_code == 200


def test_upgrade_from_the_previous_release_keeps_data_on_postgres(postgres_url: str) -> None:
    upgrade(postgres_url, "0001")
    engine = create_db_engine(postgres_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO engine_connections (id, name, kind, endpoint, options, created_at)"
                    " VALUES (gen_random_uuid(), 'old-trino', 'trino', 'http://trino:8080',"
                    " '{}'::json, now())"
                )
            )
        upgrade(postgres_url)
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT name, created_by, updated_at FROM engine_connections")
            ).all()
            assert [tuple(r) for r in rows] == [("old-trino", None, None)]
        downgrade(postgres_url, "0001")
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM engine_connections")).scalar() == 1
        upgrade(postgres_url)
    finally:
        engine.dispose()


def test_concurrent_workers_claim_each_job_exactly_once(postgres_url: str) -> None:
    upgrade(postgres_url)
    app = _app(postgres_url, worker_enabled=False)
    container: Container = app.state.container
    submitted = {
        container.jobs.submit(job_type="x", payload={}, requested_by="t", timeout_seconds=5).id
        for _ in range(40)
    }
    claimed: list[uuid.UUID] = []
    lock = threading.Lock()
    errors: list[BaseException] = []

    def worker(name: str) -> None:
        try:
            while (job := container.jobs.claim_next(name)) is not None:
                with lock:
                    claimed.append(job.id)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    container.dispose()
    assert not errors
    assert len(claimed) == len(set(claimed)), "a job was claimed twice"
    assert set(claimed) == submitted, "a queued job was never claimed"


def test_job_lifecycle_end_to_end_on_postgres(postgres_url: str) -> None:
    upgrade(postgres_url)
    app = _app(postgres_url)
    with TestClient(app, headers=AUTH) as client:
        client.post("/api/v1/connections", json={**TRINO_BODY, "endpoint": "http://127.0.0.1:9"})
        job = client.post(
            "/api/v1/jobs",
            json={"type": "connection.health_check", "payload": {"connection": "trino-main"}},
        ).json()
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        assert asyncio.run(JobWorker(container, worker_id="it").run_once()) is True
        done = client.get(f"/api/v1/jobs/{job['id']}").json()
        assert done["status"] == "succeeded"
        assert done["result"]["state"] == "unhealthy"  # nothing listens there: a SUCCESSFUL probe
