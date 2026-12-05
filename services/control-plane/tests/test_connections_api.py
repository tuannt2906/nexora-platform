from __future__ import annotations

from collections.abc import Callable

import httpx
from cp_support import TRINO_BODY
from fastapi.testclient import TestClient

Handler = dict[str, Callable[[httpx.Request], httpx.Response]]


def test_connection_lifecycle_and_audit(client: TestClient) -> None:
    created = client.post("/api/v1/connections", json=TRINO_BODY)
    assert created.status_code == 201
    assert created.json()["name"] == "trino-main"

    assert [c["name"] for c in client.get("/api/v1/connections").json()] == ["trino-main"]
    assert client.get("/api/v1/connections/trino-main").json()["kind"] == "trino"

    assert client.delete("/api/v1/connections/trino-main").status_code == 204
    assert client.get("/api/v1/connections/trino-main").status_code == 404
    assert client.delete("/api/v1/connections/trino-main").status_code == 404

    events = client.get("/api/v1/audit-events", params={"limit": 500}).json()
    actions = [e["action"] for e in events if e["action"].startswith("connection.")]
    assert sorted(actions) == ["connection.created", "connection.deleted"]
    assert {e["actor"] for e in events if e["action"].startswith("connection.")} == {
        "token:bootstrap"
    }


def test_duplicate_name_conflicts(client: TestClient) -> None:
    assert client.post("/api/v1/connections", json=TRINO_BODY).status_code == 201
    response = client.post("/api/v1/connections", json=TRINO_BODY)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_engine_kind_without_adapter_is_404(client: TestClient) -> None:
    body = {**TRINO_BODY, "kind": "flink", "name": "flink-a"}  # test registry only has trino
    response = client.post("/api/v1/connections", json=body)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_validation_errors_use_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/connections", json={**TRINO_BODY, "name": "Bad Name"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


def test_ssrf_sensitive_endpoints_rejected(client: TestClient) -> None:
    for endpoint in (
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/",
        "file:///etc/passwd",
        "gopher://x:1",
        "bad endpoint with spaces",
    ):
        response = client.post("/api/v1/connections", json={**TRINO_BODY, "endpoint": endpoint})
        assert response.status_code == 422, endpoint


def test_extra_fields_forbidden(client: TestClient) -> None:
    response = client.post("/api/v1/connections", json={**TRINO_BODY, "password": "hunter2"})
    assert response.status_code == 422


def test_health_probe_healthy_degraded_unhealthy(
    client: TestClient, trino_handler: Handler
) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)

    healthy = client.get("/api/v1/connections/trino-main/health").json()
    assert healthy["health"]["state"] == "healthy"
    assert healthy["maturity"] == "probe"

    trino_handler["fn"] = lambda _r: httpx.Response(200, json={"starting": True})
    degraded = client.get("/api/v1/connections/trino-main/health").json()
    assert degraded["health"]["state"] == "degraded"

    def refuse(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    trino_handler["fn"] = refuse
    down = client.get("/api/v1/health/connections").json()
    assert down[0]["health"]["state"] == "unhealthy"


def test_health_of_missing_connection_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/connections/missing/health").status_code == 404


def test_probe_path_cannot_redirect_the_probe_to_another_host(client: TestClient) -> None:
    for bad in ("@169.254.169.254/latest", "health", "//evil.example/x", "/a?b=c", "/a b", "/x#f"):
        body = {**TRINO_BODY, "options": {"probe_path": bad}}
        response = client.post("/api/v1/connections", json=body)
        assert response.status_code == 422, bad
    ok = client.post(
        "/api/v1/connections", json={**TRINO_BODY, "options": {"probe_path": "/custom/health"}}
    )
    assert ok.status_code == 201


def test_credentials_in_endpoint_are_rejected(client: TestClient) -> None:
    body = {**TRINO_BODY, "endpoint": "http://admin:hunter2@trino:8080"}  # pragma: allowlist secret
    response = client.post("/api/v1/connections", json=body)
    assert response.status_code == 422
    assert "hunter2" not in response.text


def test_update_connection_changes_only_what_is_sent(client: TestClient) -> None:
    client.post(
        "/api/v1/connections",
        json={**TRINO_BODY, "secret_ref": "k8s://ns/old", "options": {"a": "1"}},
    )
    changed = client.patch(
        "/api/v1/connections/trino-main",
        json={"endpoint": "https://trino.internal:8443", "options": {"probe_path": "/v1/info"}},
    )
    assert changed.status_code == 200
    body = changed.json()
    assert body["endpoint"] == "https://trino.internal:8443"
    assert body["options"] == {"probe_path": "/v1/info"}
    assert body["secret_ref"] == "k8s://ns/old"  # untouched
    assert body["updated_at"] is not None
    assert body["kind"] == "trino"

    cleared = client.patch("/api/v1/connections/trino-main", json={"clear_secret_ref": True})
    assert cleared.json()["secret_ref"] is None
    reset = client.patch("/api/v1/connections/trino-main", json={"secret_ref": "vault://new"})
    assert reset.json()["secret_ref"] == "vault://new"


def test_update_connection_is_audited_by_field_name_only(client: TestClient) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    client.patch("/api/v1/connections/trino-main", json={"endpoint": "http://secret-host:9"})
    client.patch(
        "/api/v1/connections/trino-main", json={"endpoint": "http://secret-host:9"}
    )  # no-op
    events = client.get("/api/v1/audit-events", params={"action": "connection.updated"}).json()
    assert len(events) == 1  # the no-op wrote nothing
    assert events[0]["detail"] == {"fields": ["endpoint"]}
    assert "secret-host" not in str(events)


def test_update_connection_validation(client: TestClient) -> None:
    client.post("/api/v1/connections", json=TRINO_BODY)
    for body in (
        {"endpoint": "http://169.254.169.254/"},
        {"endpoint": "http://user:pw@host:1"},
        {"options": {"probe_path": "@evil/x"}},
        {"kind": "flink"},  # immutable
        {"name": "other"},  # immutable
    ):
        assert client.patch("/api/v1/connections/trino-main", json=body).status_code == 422, body
    assert (
        client.patch("/api/v1/connections/ghost", json={"endpoint": "http://x:1"}).status_code
        == 404
    )


def test_connection_whose_adapter_is_unavailable_reports_unknown(
    client: TestClient, container: object
) -> None:
    from nexora_control_plane.container import Container

    assert isinstance(container, Container)
    from nexora_core.engines import ConnectionSpec, EngineKind

    container.repository.create_connection(
        ConnectionSpec(kind=EngineKind.FLINK, name="flink-a", endpoint="http://flink:8081"),
        actor="test",
    )  # the test registry only knows Trino
    health = client.get("/api/v1/connections/flink-a/health").json()
    assert health["health"]["state"] == "unknown"
    assert health["maturity"] == "planned"
