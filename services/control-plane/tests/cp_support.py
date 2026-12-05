"""Shared constants/helpers for control-plane tests (importable via pytest `pythonpath`)."""

from __future__ import annotations

import atexit
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI
from pydantic import SecretStr

from nexora_control_plane.app import create_app
from nexora_control_plane.db import Base
from nexora_control_plane.settings import Settings
from nexora_core.engines import AdapterRegistry, EngineKind

_DB_DIR = Path(tempfile.mkdtemp(prefix="nexora-tests-"))
atexit.register(shutil.rmtree, _DB_DIR, ignore_errors=True)

TOKEN = "t" * 32  # bootstrap administrator token
ADMIN_USER = "admin"
ADMIN_PASSWORD = "correct-horse-battery-staple"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
TRINO_BODY = {"kind": EngineKind.TRINO.value, "name": "trino-main", "endpoint": "http://trino:8080"}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        # a file per app: SQLite in-memory shares one connection, which threads (the job worker
        # next to the request threads) must not use concurrently
        "database_url": SecretStr(
            f"sqlite+pysqlite:///{(_DB_DIR / (uuid.uuid4().hex + '.db')).as_posix()}"
        ),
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
