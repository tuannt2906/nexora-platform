"""SDK <-> API contract: the real FastAPI app is driven through the SDK over ASGI (no sockets)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from cp_support import ADMIN_PASSWORD, ADMIN_USER, TOKEN, build_app

from nexora_core.engines import AdapterRegistry, ConnectionSpec
from nexora_modules.adapters.probes import TrinoAdapter
from nexora_sdk import NexoraApiError, NexoraClient
from nexora_sdk.client import OPERATIONS

pytestmark = pytest.mark.contract

SNAPSHOT = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "control-plane.v1.json"


@pytest.fixture
async def transport() -> AsyncIterator[httpx.ASGITransport]:
    registry = AdapterRegistry()

    def factory(spec: ConnectionSpec) -> TrinoAdapter:
        mock = httpx.MockTransport(lambda _r: httpx.Response(200, json={"starting": False}))
        return TrinoAdapter(spec, client=httpx.AsyncClient(transport=mock))

    registry.register(TrinoAdapter.descriptor, factory)
    app = build_app(registry, worker_enabled=True, worker_poll_seconds=0.1)
    # ASGITransport does not run the lifespan: enter it so the bootstrap admin and the worker exist
    async with app.router.lifespan_context(app):
        yield httpx.ASGITransport(app=app)


@pytest.fixture
async def sdk(transport: httpx.ASGITransport) -> AsyncIterator[NexoraClient]:
    client = NexoraClient("http://testserver", TOKEN, transport=transport)
    yield client
    await client.aclose()


async def test_sdk_exercises_connections_catalog_and_audit(sdk: NexoraClient) -> None:
    assert (await sdk.platform()).environment == "test"
    assert len(await sdk.modules()) == 12
    assert [(a.kind, a.maturity) for a in await sdk.adapters()] == [("trino", "probe")]

    created = await sdk.create_connection(kind="trino", name="t1", endpoint="http://trino:8080")
    assert created.created_by == "token:bootstrap"
    updated = await sdk.update_connection("t1", endpoint="http://trino:9090")
    assert updated.endpoint == "http://trino:9090"
    assert updated.updated_at is not None
    assert [c.name for c in await sdk.list_connections()] == ["t1"]
    assert (await sdk.get_connection("t1")).kind == "trino"
    assert (await sdk.connection_health("t1")).health.state == "healthy"
    assert [h.name for h in await sdk.all_connection_health()] == ["t1"]

    asset = await sdk.create_asset(
        name="sales.orders", kind="table", connection="t1", tags=["gold"], owner="sales"
    )
    assert asset.tags == ["gold"]
    assert [a.name for a in await sdk.list_assets(tag="gold")] == ["sales.orders"]
    assert (await sdk.get_asset("sales.orders")).connection == "t1"
    assert (await sdk.update_asset("sales.orders", description="orders")).description == "orders"
    await sdk.delete_asset("sales.orders")

    events = await sdk.audit_events(limit=50, action="connection.created")
    assert [e.target for e in events] == ["t1"]
    await sdk.delete_connection("t1")
    assert await sdk.list_connections() == []


async def test_sdk_runs_a_job_to_completion(sdk: NexoraClient) -> None:
    await sdk.create_connection(kind="trino", name="t2", endpoint="http://trino:8080")
    assert {t.name for t in await sdk.job_types()} >= {"connection.health_check"}
    job = await sdk.submit_job("connection.health_check", {"connection": "t2"}, timeout_seconds=30)
    assert job.status == "queued"
    done = await sdk.wait_for_job(job.id, max_wait_seconds=15, poll_interval=0.1)
    assert done.status == "succeeded"
    assert done.result is not None
    assert done.result["state"] == "healthy"
    assert [j.id for j in await sdk.list_jobs(status="succeeded")] == [job.id]

    queued = await sdk.submit_job("connections.health_sweep")
    cancelled = await sdk.cancel_job(queued.id)
    assert cancelled.status in {"cancelled", "running", "succeeded"}  # the worker may be faster


async def test_sdk_retry_of_a_failed_job(sdk: NexoraClient) -> None:
    await sdk.create_connection(kind="trino", name="t3", endpoint="http://trino:8080")
    job = await sdk.submit_job("connection.health_check", {"connection": "t3"})
    await sdk.delete_connection("t3")  # the job will now fail: its connection is gone
    done = await sdk.wait_for_job(job.id, max_wait_seconds=15, poll_interval=0.1)
    assert done.status == "failed"
    retried = await sdk.retry_job(job.id)
    assert retried.retry_of == job.id


async def test_wait_for_job_times_out(sdk: NexoraClient) -> None:
    transport = httpx.MockTransport(
        lambda _r: httpx.Response(
            200,
            json={
                "id": "j1",
                "type": "x",
                "status": "running",
                "payload": {},
                "result": None,
                "error": None,
                "requested_by": "t",
                "created_at": "2026-01-01T00:00:00Z",
                "started_at": None,
                "finished_at": None,
                "attempts": 1,
                "max_attempts": 1,
                "timeout_seconds": 5,
                "cancel_requested": False,
                "retry_of": None,
            },
        )
    )
    async with NexoraClient("http://x", TOKEN, transport=transport) as client:
        with pytest.raises(TimeoutError):
            await client.wait_for_job("j1", max_wait_seconds=0.2, poll_interval=0.05)


async def test_sdk_login_logout_and_token_management(transport: httpx.ASGITransport) -> None:
    async with NexoraClient("http://testserver", transport=transport) as client:
        with pytest.raises(NexoraApiError) as unauthenticated:
            await client.me()
        assert unauthenticated.value.status == 401

        session = await client.login(ADMIN_USER, ADMIN_PASSWORD)
        assert session.user.role == "admin"
        me = await client.me()
        assert (me.subject, me.kind) == ("user:admin", "session")

        created = await client.create_token(name="sdk-bot", role="viewer", expires_in_days=7)
        assert created.token.startswith("nxt_")
        assert {t.name for t in await client.list_tokens()} == {"bootstrap", "sdk-bot"}
        async with NexoraClient("http://testserver", created.token, transport=transport) as bot:
            assert (await bot.me()).role == "viewer"
            with pytest.raises(NexoraApiError) as forbidden:
                await bot.create_connection(kind="trino", name="x", endpoint="http://x:1")
            assert (forbidden.value.status, forbidden.value.code) == (403, "forbidden")
        await client.revoke_token(created.id)
        async with NexoraClient("http://testserver", created.token, transport=transport) as bot:
            with pytest.raises(NexoraApiError):
                await bot.me()

        await client.logout()
        with pytest.raises(NexoraApiError):
            await client.me()


async def test_sdk_login_failure(transport: httpx.ASGITransport) -> None:
    async with NexoraClient("http://testserver", transport=transport) as client:
        with pytest.raises(NexoraApiError) as err:
            await client.login(ADMIN_USER, "wrong-password-long")
        assert (err.value.status, err.value.code) == (401, "unauthorized")


async def test_sdk_surfaces_error_envelope(sdk: NexoraClient) -> None:
    with pytest.raises(NexoraApiError) as err:
        await sdk.get_connection("missing")
    assert (err.value.status, err.value.code) == (404, "not_found")


async def test_non_json_errors_are_wrapped() -> None:
    transport = httpx.MockTransport(lambda _r: httpx.Response(502, text="bad gateway"))
    async with NexoraClient("http://x", TOKEN, transport=transport) as client:
        with pytest.raises(NexoraApiError) as err:
            await client.platform()
    assert err.value.code == "http_error"


def test_every_sdk_operation_exists_in_openapi_snapshot() -> None:
    paths = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["paths"]
    for method, path in OPERATIONS:
        assert path in paths, f"SDK calls {path} which is not in the API contract"
        assert method.lower() in paths[path], f"{method} {path} missing from the API contract"
