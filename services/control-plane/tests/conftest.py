from __future__ import annotations

from collections.abc import Callable, Iterator

import httpx
import pytest
from cp_support import ADMIN_PASSWORD, ADMIN_USER, AUTH, bearer, make_settings
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexora_control_plane.app import create_app
from nexora_control_plane.container import Container
from nexora_control_plane.db import Base
from nexora_core.engines import AdapterRegistry, ConnectionSpec
from nexora_modules.adapters.probes import TrinoAdapter

TrinoHandler = dict[str, Callable[[httpx.Request], httpx.Response]]


@pytest.fixture
def trino_handler() -> TrinoHandler:
    """Mutable holder so a test can choose how the mocked Trino answers."""
    return {"fn": lambda _req: httpx.Response(200, json={"starting": False, "nodeVersion": {}})}


@pytest.fixture
def registry(trino_handler: TrinoHandler) -> AdapterRegistry:
    reg = AdapterRegistry()

    def factory(spec: ConnectionSpec) -> TrinoAdapter:
        transport = httpx.MockTransport(lambda req: trino_handler["fn"](req))
        return TrinoAdapter(spec, client=httpx.AsyncClient(transport=transport))

    reg.register(TrinoAdapter.descriptor, factory)
    return reg


@pytest.fixture
def app(registry: AdapterRegistry) -> FastAPI:
    application = create_app(make_settings(), registry=registry)
    Base.metadata.create_all(application.state.container.db_engine)
    return application


@pytest.fixture
def container(app: FastAPI) -> Container:
    result: Container = app.state.container
    return result


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """An administrator authenticated with the bootstrap service token."""
    with TestClient(app) as test_client:
        test_client.headers.update(AUTH)
        yield test_client


@pytest.fixture
def anonymous(client: TestClient) -> TestClient:
    """Same app, no credentials."""
    other = TestClient(client.app)
    return other


@pytest.fixture
def login(client: TestClient) -> Callable[[str, str], str]:
    def do_login(username: str, password: str) -> str:
        response = TestClient(client.app).post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 200, response.text
        token: str = response.json()["token"]
        return token

    return do_login


@pytest.fixture
def as_role(
    client: TestClient, login: Callable[[str, str], str]
) -> Callable[[str], dict[str, str]]:
    """Create a user with the given role (once) and return its session headers."""
    password = "a-long-enough-password"

    def make(role: str) -> dict[str, str]:
        if role == "admin":
            return bearer(login(ADMIN_USER, ADMIN_PASSWORD))
        created = client.post(
            "/api/v1/users",
            json={"username": f"user-{role}", "password": password, "role": role},
        )
        assert created.status_code in (201, 409), created.text
        return bearer(login(f"user-{role}", password))

    return make
