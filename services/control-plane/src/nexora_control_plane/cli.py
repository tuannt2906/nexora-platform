"""Break-glass administration from the server: ``python -m nexora_control_plane.cli <command>``.

For when nobody can log in (lost administrator password, locked account). It talks to the database
directly, so it needs shell access to the deployment and only ``NEXORA_DATABASE_URL``. Passwords are
read from stdin or from ``NEXORA_CLI_PASSWORD``, never from the command line (process lists, shell
history). Every action is audited with the actor ``cli``.

    printf '%s' "$PW" | python -m nexora_control_plane.cli reset-password alice --password-stdin
    python -m nexora_control_plane.cli unlock alice
    python -m nexora_control_plane.cli create-admin recovery --password-stdin
"""

from __future__ import annotations

import argparse
import os
import sys

from nexora_control_plane.authz import Role
from nexora_control_plane.db import Repository, create_db_engine
from nexora_control_plane.identity import IdentityRepository
from nexora_core.errors import NexoraError

ACTOR = "cli"


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.read().rstrip("\r\n")
    password = os.environ.get("NEXORA_CLI_PASSWORD", "")
    if not password:
        raise NexoraError("provide the password with --password-stdin or NEXORA_CLI_PASSWORD")
    return password


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m nexora_control_plane.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-admin", help="create an administrator account")
    create.add_argument("username")
    create.add_argument("--password-stdin", action="store_true")
    reset = sub.add_parser(
        "reset-password", help="set a new password; also re-activates and unlocks the user"
    )
    reset.add_argument("username")
    reset.add_argument("--password-stdin", action="store_true")
    unlock = sub.add_parser("unlock", help="clear a lockout after failed logins")
    unlock.add_argument("username")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    url = os.environ.get("NEXORA_DATABASE_URL")
    if not url:
        sys.stderr.write("NEXORA_DATABASE_URL is required\n")
        return 2
    engine = create_db_engine(url)
    try:
        identity = IdentityRepository(Repository(engine).sessions)
        if args.command == "create-admin":
            user = identity.create_user(
                username=args.username,
                password=_read_password(args.password_stdin),
                role=Role.ADMIN,
                display_name=None,
                actor=ACTOR,
            )
            sys.stdout.write(f"administrator '{user.username}' created\n")
        elif args.command == "reset-password":
            user = identity.update_user(
                args.username,
                actor=ACTOR,
                new_password=_read_password(args.password_stdin),
                is_active=True,
            )
            sys.stdout.write(f"password of '{user.username}' reset; sessions revoked\n")
        else:
            user = identity.unlock_user(args.username, actor=ACTOR)
            sys.stdout.write(f"'{user.username}' unlocked\n")
    except NexoraError as exc:
        sys.stderr.write(f"error: {exc.message}\n")
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
