"""Run database migrations.

    python -m nexora_control_plane.migrate                 # upgrade to head (idempotent)
    python -m nexora_control_plane.migrate <revision>      # upgrade to a specific revision
    python -m nexora_control_plane.migrate downgrade <rev> # LAST RESORT: see upgrade-rollback.md

Reads only ``NEXORA_DATABASE_URL`` (so the migration Job needs no other secret). Migrations are
expand-only (ADR-0010): rolling the application back never requires a downgrade.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from nexora_control_plane.db import create_db_engine

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _run(url: str, action: str, revision: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR))
    engine = create_db_engine(url)
    try:
        with engine.begin() as connection:
            cfg.attributes["connection"] = connection
            if action == "downgrade":
                command.downgrade(cfg, revision)
            else:
                command.upgrade(cfg, revision)
    finally:
        engine.dispose()


def upgrade(url: str, revision: str = "head") -> None:
    _run(url, "upgrade", revision)


def downgrade(url: str, revision: str) -> None:
    _run(url, "downgrade", revision)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    url = os.environ.get("NEXORA_DATABASE_URL")
    if not url:
        sys.stderr.write("NEXORA_DATABASE_URL is required\n")
        return 2
    if args and args[0] == "downgrade":
        if len(args) != 2:
            sys.stderr.write("usage: migrate downgrade <revision>\n")
            return 2
        downgrade(url, args[1])
        sys.stdout.write(f"downgraded to {args[1]}\n")
        return 0
    upgrade(url, args[0] if args else "head")
    sys.stdout.write("migrations applied\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
