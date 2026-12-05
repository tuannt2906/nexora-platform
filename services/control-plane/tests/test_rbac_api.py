"""RBAC matrix: every role against every kind of endpoint, plus denial auditing."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from cp_support import TRINO_BODY
from fastapi.testclient import TestClient

from nexora_control_plane.authz import ROLE_PERMISSIONS, Permission, RbacPolicyDecisionPoint, Role
from nexora_modules.governance.models import PolicyRequest

ROLES = ["viewer", "operator", "auditor", "admin"]

# (method, path, json body, permission needed)
ENDPOINTS: list[tuple[str, str, dict[str, object] | None, Permission]] = [
    ("GET", "/api/v1/platform", None, Permission.PLATFORM_READ),
    ("GET", "/api/v1/modules", None, Permission.PLATFORM_READ),
    ("GET", "/api/v1/adapters", None, Permission.PLATFORM_READ),
    ("GET", "/api/v1/connections", None, Permission.CONNECTIONS_READ),
    ("POST", "/api/v1/connections", TRINO_BODY, Permission.CONNECTIONS_WRITE),
    ("GET", "/api/v1/health/connections", None, Permission.CONNECTIONS_PROBE),
    ("GET", "/api/v1/catalog/assets", None, Permission.CATALOG_READ),
    ("POST", "/api/v1/catalog/assets", {"name": "a1", "kind": "table"}, Permission.CATALOG_WRITE),
    ("GET", "/api/v1/jobs", None, Permission.JOBS_READ),
    (
        "POST",
        "/api/v1/jobs",
        {"type": "connections.health_sweep"},
        Permission.JOBS_SUBMIT,
    ),
    ("GET", "/api/v1/audit-events", None, Permission.AUDIT_READ),
    ("GET", "/api/v1/users", None, Permission.USERS_MANAGE),
    ("GET", "/api/v1/tokens", None, Permission.TOKENS_MANAGE),
]


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(
    ("method", "path", "body", "permission"),
    ENDPOINTS,
    ids=[f"{m} {p}" for m, p, _, _ in ENDPOINTS],
)
def test_role_matrix(
    client: TestClient,
    as_role: Callable[[str], dict[str, str]],
    role: str,
    method: str,
    path: str,
    body: dict[str, object] | None,
    permission: Permission,
) -> None:
    headers = as_role(role)
    response = TestClient(client.app).request(method, path, headers=headers, json=body)
    allowed = permission in ROLE_PERMISSIONS[Role(role)]
    if allowed:
        assert response.status_code in (200, 201), (role, path, response.text)
    else:
        assert response.status_code == 403, (role, path, response.text)
        assert response.json()["error"]["code"] == "forbidden"
        assert response.json()["error"]["details"] == {"permission": permission.value}


def test_every_permission_is_granted_to_admin_only_if_documented() -> None:
    assert ROLE_PERMISSIONS[Role.ADMIN] == frozenset(Permission)
    assert Permission.USERS_MANAGE not in ROLE_PERMISSIONS[Role.OPERATOR]
    assert Permission.AUDIT_READ in ROLE_PERMISSIONS[Role.AUDITOR]
    assert Permission.AUDIT_READ not in ROLE_PERMISSIONS[Role.OPERATOR]
    assert (
        not {Permission.CONNECTIONS_WRITE, Permission.JOBS_SUBMIT} & ROLE_PERMISSIONS[Role.AUDITOR]
    )


def test_denials_are_audited_with_the_attempted_permission(
    client: TestClient, as_role: Callable[[str], dict[str, str]]
) -> None:
    headers = as_role("viewer")
    assert TestClient(client.app).get("/api/v1/users", headers=headers).status_code == 403
    events = client.get("/api/v1/audit-events", params={"action": "access.denied"}).json()
    assert events[0]["actor"] == "user:user-viewer"
    assert events[0]["detail"] == {"permission": "users:manage", "method": "GET"}


def test_unauthenticated_requests_are_rejected_everywhere(anonymous: TestClient) -> None:
    for method, path, body, _ in ENDPOINTS:
        response = anonymous.request(method, path, json=body)
        assert response.status_code == 401, path
    assert anonymous.get("/healthz").status_code == 200
    assert anonymous.get("/readyz").status_code == 200


async def test_policy_decision_point_is_default_deny() -> None:
    pdp = RbacPolicyDecisionPoint({"user:a": Role.VIEWER})
    ask = lambda subject, action: pdp.decide(  # noqa: E731
        PolicyRequest(subject=subject, action=action, resource="x")
    )
    assert (await ask("user:a", "platform:read")).allowed
    assert not (await ask("user:a", "connections:write")).allowed
    assert not (await ask("user:stranger", "platform:read")).allowed
    assert not (await ask("user:a", "made:up")).allowed
