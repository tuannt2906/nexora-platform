"""Async client for the NEXORA Control Plane API."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from types import TracebackType
from typing import Any, Self, TypeVar

import httpx
from pydantic import BaseModel, TypeAdapter

from nexora_sdk.models import (
    Adapter,
    Asset,
    AuditEvent,
    Connection,
    ConnectionHealth,
    CreatedToken,
    Job,
    JobType,
    Me,
    Module,
    PlatformInfo,
    Session,
    Token,
)

T = TypeVar("T", bound=BaseModel)

#: (HTTP method, OpenAPI path template) pairs this SDK calls. Checked against the committed
#: OpenAPI snapshot by the contract tests, so the SDK cannot drift from the server silently.
OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/platform"),
        ("GET", "/api/v1/modules"),
        ("GET", "/api/v1/adapters"),
        ("GET", "/api/v1/connections"),
        ("POST", "/api/v1/connections"),
        ("GET", "/api/v1/connections/{name}"),
        ("PATCH", "/api/v1/connections/{name}"),
        ("DELETE", "/api/v1/connections/{name}"),
        ("GET", "/api/v1/connections/{name}/health"),
        ("GET", "/api/v1/health/connections"),
        ("GET", "/api/v1/audit-events"),
        ("GET", "/api/v1/catalog/assets"),
        ("POST", "/api/v1/catalog/assets"),
        ("GET", "/api/v1/catalog/assets/{name}"),
        ("PATCH", "/api/v1/catalog/assets/{name}"),
        ("DELETE", "/api/v1/catalog/assets/{name}"),
        ("GET", "/api/v1/jobs"),
        ("POST", "/api/v1/jobs"),
        ("GET", "/api/v1/jobs/types"),
        ("GET", "/api/v1/jobs/{job_id}"),
        ("POST", "/api/v1/jobs/{job_id}/cancel"),
        ("POST", "/api/v1/jobs/{job_id}/retry"),
        ("GET", "/api/v1/tokens"),
        ("POST", "/api/v1/tokens"),
        ("DELETE", "/api/v1/tokens/{token_id}"),
    }
)


class NexoraApiError(Exception):
    """The API answered with an error envelope (or an unparseable error)."""

    def __init__(
        self, status: int, code: str, message: str, details: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.details = dict(details or {})


class NexoraClient:
    """Typed access to ``/api/v1``.

    Authenticate with a service token (``NexoraClient(url, token)``) or with credentials
    (``NexoraClient(url)`` then ``await client.login(username, password)``).

    >>> async with NexoraClient("https://nexora.example", token) as client:  # doctest: +SKIP
    ...     job = await client.submit_job("connections.health_sweep")
    ...     job = await client.wait_for_job(job.id)
    """

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        *,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"} if token else {},
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        response = await self._http.request(method, path, **kwargs)
        if response.is_success:
            return response
        try:
            error = response.json()["error"]
            raise NexoraApiError(
                response.status_code, error["code"], error["message"], error.get("details")
            )
        except (ValueError, KeyError, TypeError):
            raise NexoraApiError(
                response.status_code, "http_error", response.text[:200] or response.reason_phrase
            ) from None

    async def _get(self, path: str, model: type[T], **kwargs: Any) -> T:
        return model.model_validate((await self._request("GET", path, **kwargs)).json())

    async def _get_list(self, path: str, model: type[T], **kwargs: Any) -> list[T]:
        payload = (await self._request("GET", path, **kwargs)).json()
        return TypeAdapter(list[model]).validate_python(payload)  # type: ignore[valid-type]

    # ------------------------------------------------------------------ auth

    async def login(self, username: str, password: str) -> Session:
        """Exchange credentials for a session token; the client uses it from now on."""
        response = await self._request(
            "POST", "/api/v1/auth/login", json={"username": username, "password": password}
        )
        session = Session.model_validate(response.json())
        self._http.headers["Authorization"] = f"Bearer {session.token}"
        return session

    async def logout(self) -> None:
        await self._request("POST", "/api/v1/auth/logout")
        self._http.headers.pop("Authorization", None)

    async def me(self) -> Me:
        return await self._get("/api/v1/auth/me", Me)

    async def create_token(
        self, *, name: str, role: str, expires_in_days: int | None = None
    ) -> CreatedToken:
        """Create a service token. The plaintext is returned ONCE."""
        body: dict[str, Any] = {"name": name, "role": role, "expires_in_days": expires_in_days}
        response = await self._request("POST", "/api/v1/tokens", json=body)
        return CreatedToken.model_validate(response.json())

    async def list_tokens(self) -> list[Token]:
        return await self._get_list("/api/v1/tokens", Token)

    async def revoke_token(self, token_id: str) -> None:
        await self._request("DELETE", f"/api/v1/tokens/{token_id}")

    # -------------------------------------------------------------- platform

    async def platform(self) -> PlatformInfo:
        return await self._get("/api/v1/platform", PlatformInfo)

    async def modules(self) -> list[Module]:
        return await self._get_list("/api/v1/modules", Module)

    async def adapters(self) -> list[Adapter]:
        return await self._get_list("/api/v1/adapters", Adapter)

    # ----------------------------------------------------------- connections

    async def list_connections(self) -> list[Connection]:
        return await self._get_list("/api/v1/connections", Connection)

    async def create_connection(
        self,
        *,
        kind: str,
        name: str,
        endpoint: str,
        secret_ref: str | None = None,
        options: Mapping[str, str] | None = None,
    ) -> Connection:
        body = {
            "kind": kind,
            "name": name,
            "endpoint": endpoint,
            "secret_ref": secret_ref,
            "options": dict(options or {}),
        }
        response = await self._request("POST", "/api/v1/connections", json=body)
        return Connection.model_validate(response.json())

    async def get_connection(self, name: str) -> Connection:
        return await self._get(f"/api/v1/connections/{name}", Connection)

    async def update_connection(
        self,
        name: str,
        *,
        endpoint: str | None = None,
        secret_ref: str | None = None,
        clear_secret_ref: bool = False,
        options: Mapping[str, str] | None = None,
    ) -> Connection:
        body: dict[str, Any] = {"clear_secret_ref": clear_secret_ref}
        if endpoint is not None:
            body["endpoint"] = endpoint
        if secret_ref is not None:
            body["secret_ref"] = secret_ref
        if options is not None:
            body["options"] = dict(options)
        response = await self._request("PATCH", f"/api/v1/connections/{name}", json=body)
        return Connection.model_validate(response.json())

    async def delete_connection(self, name: str) -> None:
        await self._request("DELETE", f"/api/v1/connections/{name}")

    async def connection_health(self, name: str) -> ConnectionHealth:
        return await self._get(f"/api/v1/connections/{name}/health", ConnectionHealth)

    async def all_connection_health(self) -> list[ConnectionHealth]:
        return await self._get_list("/api/v1/health/connections", ConnectionHealth)

    async def audit_events(
        self, limit: int = 100, *, actor: str | None = None, action: str | None = None
    ) -> list[AuditEvent]:
        params: dict[str, Any] = {"limit": limit}
        if actor:
            params["actor"] = actor
        if action:
            params["action"] = action
        return await self._get_list("/api/v1/audit-events", AuditEvent, params=params)

    # --------------------------------------------------------------- catalog

    async def list_assets(
        self,
        *,
        q: str | None = None,
        kind: str | None = None,
        connection: str | None = None,
        tag: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Asset]:
        params = {
            k: v
            for k, v in {
                "q": q,
                "kind": kind,
                "connection": connection,
                "tag": tag,
                "limit": limit,
                "offset": offset,
            }.items()
            if v is not None
        }
        return await self._get_list("/api/v1/catalog/assets", Asset, params=params)

    async def create_asset(
        self,
        *,
        name: str,
        kind: str,
        connection: str | None = None,
        description: str | None = None,
        owner: str | None = None,
        tags: list[str] | None = None,
    ) -> Asset:
        body = {
            "name": name,
            "kind": kind,
            "connection": connection,
            "description": description,
            "owner": owner,
            "tags": tags or [],
        }
        response = await self._request("POST", "/api/v1/catalog/assets", json=body)
        return Asset.model_validate(response.json())

    async def get_asset(self, name: str) -> Asset:
        return await self._get(f"/api/v1/catalog/assets/{name}", Asset)

    async def update_asset(self, name: str, **changes: Any) -> Asset:
        """Partial update (``description``, ``owner``, ``tags``, ``connection``, ...)."""
        response = await self._request("PATCH", f"/api/v1/catalog/assets/{name}", json=changes)
        return Asset.model_validate(response.json())

    async def delete_asset(self, name: str) -> None:
        await self._request("DELETE", f"/api/v1/catalog/assets/{name}")

    # ------------------------------------------------------------------ jobs

    async def job_types(self) -> list[JobType]:
        return await self._get_list("/api/v1/jobs/types", JobType)

    async def submit_job(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout_seconds: int | None = None,
        max_attempts: int = 1,
    ) -> Job:
        body: dict[str, Any] = {
            "type": job_type,
            "payload": dict(payload or {}),
            "max_attempts": max_attempts,
        }
        if timeout_seconds is not None:
            body["timeout_seconds"] = timeout_seconds
        response = await self._request("POST", "/api/v1/jobs", json=body)
        return Job.model_validate(response.json())

    async def get_job(self, job_id: str) -> Job:
        return await self._get(f"/api/v1/jobs/{job_id}", Job)

    async def list_jobs(
        self,
        *,
        status: str | None = None,
        job_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        if job_type:
            params["type"] = job_type
        return await self._get_list("/api/v1/jobs", Job, params=params)

    async def cancel_job(self, job_id: str) -> Job:
        response = await self._request("POST", f"/api/v1/jobs/{job_id}/cancel")
        return Job.model_validate(response.json())

    async def retry_job(self, job_id: str) -> Job:
        response = await self._request("POST", f"/api/v1/jobs/{job_id}/retry")
        return Job.model_validate(response.json())

    async def wait_for_job(
        self, job_id: str, *, max_wait_seconds: float = 60.0, poll_interval: float = 1.0
    ) -> Job:
        """Poll until the job reaches a terminal state; raises ``TimeoutError`` otherwise."""
        deadline = time.monotonic() + max_wait_seconds
        while True:
            job = await self.get_job(job_id)
            if job.is_finished:
                return job
            if time.monotonic() >= deadline:
                raise TimeoutError(f"job {job_id} still {job.status} after {max_wait_seconds}s")
            await asyncio.sleep(poll_interval)
