"""Shared constants/helpers for control-plane tests (importable via pytest `pythonpath`)."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import SecretStr

from nexora_control_plane.app import create_app
from nexora_control_plane.db import Base
from nexora_control_plane.settings import Settings
from nexora_core.engines import AdapterRegistry, EngineKind

TOKEN = "t" * 32  # bootstrap administrator token
ADMIN_USER = "admin"
ADMIN_PASSWORD = "correct-horse-battery-staple"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TRINO_BODY = {"kind": EngineKind.TRINO.value, "name": "trino-main", "endpoint": "http://trino:8080"}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": SecretStr("sqlite+pysqlite:///:memory:"),
        "bootstrap_admin_token": SecretStr(TOKEN),
        "bootstrap_admin_password": SecretStr(ADMIN_PASSWORD),
        "environment": "test",
        "log_json": False,
        "log_level": "WARNING",
        "worker_enabled": False,  # tests drive the worker explicitly
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def build_app(registry: AdapterRegistry | None = None, **overrides: object) -> FastAPI:
    """An app on an in-memory database with the schema created (what migrations produce)."""
    app = create_app(make_settings(**overrides), registry=registry)
    Base.metadata.create_all(app.state.container.db_engine)
    return app
