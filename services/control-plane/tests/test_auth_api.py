"""Login/logout/me/password and administration of users and service tokens over HTTP."""

from __future__ import annotations

from collections.abc import Callable

from cp_support import ADMIN_PASSWORD, ADMIN_USER, bearer
from fastapi.testclient import TestClient

from nexora_control_plane.container import Container

NEW_PASSWORD = "a-long-enough-password"


def _login(client: TestClient, username: str, password: str) -> object:
    return TestClient(client.app).post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )


def test_login_returns_a_working_session_token(client: TestClient) -> None:
    response = _login(client, ADMIN_USER, ADMIN_PASSWORD)
    assert response.status_code == 200  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["token"].startswith("nxs_")
    assert body["user"]["username"] == ADMIN_USER
    assert body["user"]["role"] == "admin"
    assert "password" not in str(body)

    other = TestClient(client.app)
    me = other.get("/api/v1/auth/me", headers=bearer(body["token"]))
    assert me.status_code == 200
    assert me.json()["subject"] == "user:admin"
    assert "users:manage" in me.json()["permissions"]


def test_login_failures_are_indistinguishable(client: TestClient) -> None:
    unknown = _login(client, "ghost-user", "whatever-long-password")
    wrong = _login(client, ADMIN_USER, "wrong-password-long")
    for response in (unknown, wrong):
        assert response.status_code == 401  # type: ignore[attr-defined]
        assert response.json()["error"]["message"] == "invalid credentials"  # type: ignore[attr-defined]


def test_account_lockout_over_http(client: TestClient, container: Container) -> None:
    attempts = container.settings.login_max_failures
    for _ in range(attempts):
        assert _login(client, ADMIN_USER, "wrong-password-long").status_code == 401  # type: ignore[attr-defined]
    locked = _login(client, ADMIN_USER, ADMIN_PASSWORD)
    assert locked.status_code == 401  # type: ignore[attr-defined]
    events = client.get("/api/v1/audit-events", params={"limit": 500}).json()
    assert "auth.login_blocked" in {e["action"] for e in events}


def test_logout_revokes_the_session(client: TestClient) -> None:
    token = _login(client, ADMIN_USER, ADMIN_PASSWORD).json()["token"]  # type: ignore[attr-defined]
    session = TestClient(client.app)
    assert session.post("/api/v1/auth/logout", headers=bearer(token)).status_code == 204
    assert session.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_service_tokens_cannot_use_logout(client: TestClient) -> None:
    assert client.post("/api/v1/auth/logout").status_code == 422


def test_password_change_flow(client: TestClient, as_role: Callable[[str], dict[str, str]]) -> None:
    headers = as_role("operator")
    session = TestClient(client.app)
    bad = session.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "wrong", "new_password": "brand-new-long-password"},
    )
    assert bad.status_code == 422
    weak = session.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": NEW_PASSWORD, "new_password": "short"},
    )
    assert weak.status_code == 422
    ok = session.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": NEW_PASSWORD, "new_password": "brand-new-long-password"},
    )
    assert ok.status_code == 204
    assert _login(client, "user-operator", "brand-new-long-password").status_code == 200  # type: ignore[attr-defined]
    assert _login(client, "user-operator", NEW_PASSWORD).status_code == 401  # type: ignore[attr-defined]


def test_user_administration(client: TestClient) -> None:
    created = client.post(
        "/api/v1/users",
        json={"username": "carol", "password": NEW_PASSWORD, "role": "viewer", "display_name": "C"},
    )
    assert created.status_code == 201
    assert created.json()["role"] == "viewer"
    assert "password" not in created.text
    assert (
        client.post(
            "/api/v1/users", json={"username": "carol", "password": NEW_PASSWORD, "role": "viewer"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/users",
            json={"username": "Bad Name", "password": NEW_PASSWORD, "role": "viewer"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/users", json={"username": "dave", "password": "short", "role": "viewer"}
        ).status_code
        == 422
    )

    listing = client.get("/api/v1/users")
    assert listing.headers["x-total-count"] == "2"  # admin + carol
    updated = client.patch("/api/v1/users/carol", json={"role": "operator"})
    assert updated.json()["role"] == "operator"
    assert client.get("/api/v1/users/ghost").status_code == 404

    deactivated = client.patch("/api/v1/users/carol", json={"is_active": False})
    assert deactivated.json()["is_active"] is False
    assert _login(client, "carol", NEW_PASSWORD).status_code == 401  # type: ignore[attr-defined]

    reset = client.patch(
        "/api/v1/users/carol", json={"is_active": True, "new_password": "reset-by-admin-long"}
    )
    assert reset.status_code == 200
    assert _login(client, "carol", "reset-by-admin-long").status_code == 200  # type: ignore[attr-defined]


def test_the_last_admin_is_protected_over_http(client: TestClient) -> None:
    response = client.patch(f"/api/v1/users/{ADMIN_USER}", json={"role": "viewer"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_service_token_lifecycle(client: TestClient) -> None:
    created = client.post(
        "/api/v1/tokens", json={"name": "ci-bot", "role": "operator", "expires_in_days": 30}
    )
    assert created.status_code == 201
    token = created.json()["token"]
    assert token.startswith("nxt_")
    assert created.json()["expires_at"] is not None

    # the plaintext is never retrievable again
    listing = client.get("/api/v1/tokens")
    assert "token" not in listing.json()[0]
    assert token not in listing.text

    robot = TestClient(client.app)
    me = robot.get("/api/v1/auth/me", headers=bearer(token))
    assert me.json()["subject"] == "token:ci-bot"
    assert me.json()["role"] == "operator"
    assert robot.get("/api/v1/users", headers=bearer(token)).status_code == 403

    token_id = created.json()["id"]
    assert client.delete(f"/api/v1/tokens/{token_id}").status_code == 204
    assert robot.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401
    assert client.delete(f"/api/v1/tokens/{token_id}").status_code == 204  # idempotent
    assert client.delete("/api/v1/tokens/00000000-0000-0000-0000-000000000000").status_code == 404

    assert (
        client.post("/api/v1/tokens", json={"name": "x", "role": "admin"}).status_code == 422
    )  # name pattern
    assert (
        client.post(
            "/api/v1/tokens", json={"name": "bad-days", "role": "viewer", "expires_in_days": 0}
        ).status_code
        == 422
    )


def test_audit_log_records_who_did_what(client: TestClient) -> None:
    client.post("/api/v1/tokens", json={"name": "audited-token", "role": "viewer"})
    events = client.get(
        "/api/v1/audit-events", params={"action": "token.created", "actor": "token:bootstrap"}
    ).json()
    assert events[0]["target"] == "audited-token"
    assert events[0]["request_id"]
    # secrets never reach the audit trail
    assert "nxt_" not in str(events)
