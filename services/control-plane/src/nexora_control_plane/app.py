"""Application factory."""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from nexora_control_plane import __version__
from nexora_control_plane.container import Container
from nexora_control_plane.errors import install_error_handlers
from nexora_control_plane.metrics import install_metrics
from nexora_control_plane.routes import admin, assets, auth, catalog, connections, health, jobs
from nexora_control_plane.settings import Settings
from nexora_control_plane.worker import JobWorker
from nexora_core.engines import AdapterRegistry
from nexora_core.logging import configure_logging, get_logger

QUIET_PATHS = frozenset({"/healthz", "/readyz", "/metrics"})
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def create_app(settings: Settings, *, registry: AdapterRegistry | None = None) -> FastAPI:
    configure_logging(settings.log_level, json_output=settings.log_json)
    container = Container.build(settings, registry=registry)
    log = get_logger("nexora.control_plane")
    job_recorder: list[Callable[[str, str], None]] = [lambda _t, _s: None]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("startup", version=__version__, environment=settings.environment)
        created = await asyncio.to_thread(
            container.identity.ensure_bootstrap_admin,
            username=settings.bootstrap_admin_username,
            password=(
                settings.bootstrap_admin_password.get_secret_value()
                if settings.bootstrap_admin_password
                else None
            ),
            token=(
                settings.bootstrap_admin_token.get_secret_value()
                if settings.bootstrap_admin_token
                else None
            ),
        )
        if created:
            log.warning(
                "bootstrap_admin_created", note="rotate or revoke the bootstrap credentials"
            )
        stop = asyncio.Event()
        worker_task: asyncio.Task[None] | None = None
        if settings.worker_enabled:
            worker = JobWorker(container, on_finish=lambda t, s: job_recorder[0](t, s))
            worker_task = asyncio.create_task(worker.run_forever(stop))
        try:
            yield
        finally:
            stop.set()
            if worker_task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait_for(worker_task, timeout=10)
            container.dispose()
            log.info("shutdown")

    app = FastAPI(
        title="NEXORA Control Plane API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.state.container = container

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Total-Count", "X-Request-ID"],
        )

    @app.middleware("http")
    async def _request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if request.url.path not in QUIET_PATHS:
            principal = getattr(request.state, "principal", None)
            log.info(
                "http_request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
                actor=principal.subject if principal else None,
            )
        return response

    install_error_handlers(app)
    job_recorder[0] = install_metrics(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(catalog.router)
    app.include_router(connections.router)
    app.include_router(assets.router)
    app.include_router(jobs.router)
    app.include_router(admin.router)
    return app
