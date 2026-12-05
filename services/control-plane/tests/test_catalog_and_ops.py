from __future__ import annotations

from cp_support import AUTH, build_app
from fastapi.testclient import TestClient


def test_modules_catalog_is_served_from_module_toml(client: TestClient) -> None:
    modules = client.get("/api/v1/modules").json()
    assert len(modules) == 12
    assert {"id", "maturity", "acceptance", "public_interfaces"} <= modules[0].keys()


def test_adapters_catalog_lists_honest_maturity() -> None:
    app = build_app()  # default registry: every adapter shipped
    with TestClient(app) as client:
        adapters = client.get("/api/v1/adapters", headers=AUTH).json()
    assert len(adapters) == 10
    assert {a["maturity"] for a in adapters} == {"probe"}  # nothing is claimed FUNCTIONAL


def test_metrics_exposed_with_bounded_labels(client: TestClient) -> None:
    client.get("/api/v1/connections/some-name")
    body = client.get("/metrics").text
    assert "nexora_http_requests_total" in body
    assert 'route="/api/v1/connections/{name}"' in body
    assert "some-name" not in body  # a raw path never becomes a label


def test_docs_disabled_in_production() -> None:
    app = build_app(environment="production")
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_docs_enabled_outside_production(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200


def test_cors_only_for_configured_origins() -> None:
    app = build_app(cors_origins=["https://nexora.example"])
    with TestClient(app) as client:
        ok = client.get("/healthz", headers={"Origin": "https://nexora.example"})
        bad = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == "https://nexora.example"
    assert "access-control-allow-origin" not in bad.headers


def test_security_headers_and_no_store_on_api(client: TestClient) -> None:
    api = client.get("/api/v1/platform")
    assert api.headers["x-content-type-options"] == "nosniff"
    assert api.headers["x-frame-options"] == "DENY"
    assert api.headers["cache-control"] == "no-store"
    assert "cache-control" not in client.get("/healthz").headers


def test_job_metric_is_exposed(client: TestClient) -> None:
    assert "nexora_jobs_finished_total" in client.get("/metrics").text


def test_cors_exposes_pagination_header() -> None:
    app = build_app(cors_origins=["https://nexora.example"])
    with TestClient(app) as client:
        response = client.get(
            "/api/v1/connections",
            headers={**AUTH, "Origin": "https://nexora.example"},
        )
    assert "x-total-count" in response.headers["access-control-expose-headers"].lower()


def test_start_fails_fast_when_no_administrator_can_be_created() -> None:
    import pytest

    from nexora_core.errors import ConfigurationError

    app = build_app(bootstrap_admin_password=None, bootstrap_admin_token=None)
    with pytest.raises(ConfigurationError, match="no administrator exists"), TestClient(app):
        pass


def test_embedded_worker_executes_jobs_started_by_the_app() -> None:
    import time

    app = build_app(worker_enabled=True, worker_poll_seconds=0.1)
    with TestClient(app, headers=AUTH) as client:
        job = client.post("/api/v1/jobs", json={"type": "connections.health_sweep"}).json()
        status = "queued"
        for _ in range(100):
            status = client.get(f"/api/v1/jobs/{job['id']}").json()["status"]
            if status == "succeeded":
                break
            time.sleep(0.1)
        assert status == "succeeded"
        metrics = client.get("/metrics").text
        assert (
            'nexora_jobs_finished_total{status="succeeded",type="connections.health_sweep"} 1.0'
            in metrics
        )
