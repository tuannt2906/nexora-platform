"""Behaviour of deploy/compose/scripts/{backup,restore,upgrade}.sh without Docker.

A fake `docker` (and `date`) is put first on PATH. The fake records every invocation, so the tests
prove ordering (verify before touching, backup before switching tags, rollback after a failure),
refusal paths (no --yes, no overwrite, checksum mismatch) and that secrets never reach a command
line. What only a real Docker daemon can prove is exercised by the stack-smoke workflow in CI.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "deploy" / "compose" / "scripts"
SH = shutil.which("sh")

pytestmark = pytest.mark.skipif(SH is None, reason="no POSIX sh on PATH")

SECRET = "SuperSecretDbPassword123"
FAKE_DUMP = "PGDMP-fake-dump-bytes"

DOCKER_SHIM = """#!/bin/sh
echo "docker $*" >> "$SHIM_LOG"
case "$*" in
  *"pg_restore --list"*)
    cat > /dev/null
    [ -z "${SHIM_LIST_FAIL:-}" ] || exit 1
    exit 0 ;;
  *pg_dump*)
    [ -z "${SHIM_DUMP_FAIL:-}" ] || exit 1
    [ -n "${SHIM_DUMP_EMPTY:-}" ] || printf 'PGDMP-fake-dump-bytes'
    exit 0 ;;
  *pg_restore*)
    data=$(cat)
    echo "restored-data:$data" >> "$SHIM_LOG"
    [ -z "${SHIM_RESTORE_FAIL:-}" ] || exit 1
    exit 0 ;;
  *"run --rm migrate"*)
    [ -z "${SHIM_MIGRATE_FAIL:-}" ] || exit 1
    exit 0 ;;
  *" pull"*)
    [ -z "${SHIM_PULL_FAIL:-}" ] || exit 1
    exit 0 ;;
  *" up -d"*)
    case "$*" in *" postgres"*) exit 0 ;; esac
    [ -z "${SHIM_UP_ALWAYS_FAIL:-}" ] || exit 1
    if [ -n "${SHIM_UP_FAIL_ONCE:-}" ] && [ ! -e "$SHIM_STATE/up-failed" ]; then
      touch "$SHIM_STATE/up-failed"
      exit 1
    fi
    exit 0 ;;
esac
exit 0
"""

DATE_SHIM = """#!/bin/sh
echo "${SHIM_STAMP:-20260101T000000Z}"
"""

SMOKE_SHIM = """#!/bin/sh
echo "smoke $*" >> "$SHIM_LOG"
n=$(cat "$SHIM_STATE/smoke-count" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "$SHIM_STATE/smoke-count"
[ -z "${SHIM_SMOKE_ALWAYS_FAIL:-}" ] || exit 1
if [ -n "${SHIM_SMOKE_FAIL_FIRST:-}" ] && [ "$n" -eq 1 ]; then exit 1; fi
exit 0
"""


@dataclass
class Result:
    code: int
    out: str
    err: str
    log: list[str] = field(default_factory=list)

    def calls(self, needle: str) -> list[int]:
        """Indexes of recorded docker calls containing ``needle``."""
        return [i for i, line in enumerate(self.log) if needle in line]


class Sandbox:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.shims = tmp / "shims"
        self.state = tmp / "state"
        self.backups = tmp / "backups"
        self.env_file = tmp / "nexora.env"
        self.log_file = tmp / "calls.log"
        for directory in (self.shims, self.state):
            directory.mkdir()
        for name, body in (("docker", DOCKER_SHIM), ("date", DATE_SHIM)):
            shim = self.shims / name
            shim.write_text(body, encoding="utf-8", newline="\n")
            shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        self.smoke = tmp / "fake_smoke.sh"
        self.smoke.write_text(SMOKE_SHIM, encoding="utf-8", newline="\n")
        self.write_env()

    def write_env(self, extra: str = "", tag: str = "oldtag1") -> None:
        text = (
            f"NEXORA_IMAGE_REGISTRY=ghcr.io/example/nexora\nNEXORA_IMAGE_TAG={tag}\n"
            f"NEXORA_POSTGRES_PASSWORD={SECRET}\nNEXORA_BOOTSTRAP_ADMIN_PASSWORD=bootstrap-password-1\n"
            f"{extra}"
        )
        self.env_file.write_text(text, encoding="utf-8", newline="\n")

    def run(self, script: str, *args: str, **env: str) -> Result:
        environment = {
            **os.environ,
            "PATH": f"{self.shims.as_posix()}{os.pathsep}{os.environ['PATH']}",
            "NEXORA_ENV_FILE": self.env_file.as_posix(),
            "NEXORA_BACKUP_DIR": self.backups.as_posix(),
            "NEXORA_SMOKE_SCRIPT": self.smoke.as_posix(),
            "PYTHON": "sh",
            "SHIM_LOG": self.log_file.as_posix(),
            "SHIM_STATE": self.state.as_posix(),
            "NEXORA_SKIP_PULL": "1",
            **env,
        }
        assert SH is not None
        proc = subprocess.run(
            [SH, (SCRIPTS / script).as_posix(), *args],
            capture_output=True,
            text=True,
            env=environment,
            timeout=120,
            check=False,
        )
        log = (
            self.log_file.read_text(encoding="utf-8").splitlines() if self.log_file.exists() else []
        )
        return Result(proc.returncode, proc.stdout, proc.stderr, log)

    def env_tag(self) -> str:
        for line in self.env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("NEXORA_IMAGE_TAG="):
                return line.split("=", 1)[1]
        return ""

    def env_backups(self) -> list[Path]:
        return sorted(self.tmp.glob("nexora.env.bak-*"))


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


def _make_dump(
    box: Sandbox, name: str = "nexora-20250101T000000Z.dump", content: str = FAKE_DUMP
) -> Path:
    import hashlib

    box.backups.mkdir(exist_ok=True)
    dump = box.backups / name
    dump.write_text(content, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(dump.read_bytes()).hexdigest()
    (box.backups / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return dump


# ------------------------------------------------------------------------------------- backup


def test_scripts_are_posix_and_have_no_bashisms() -> None:
    for script in SCRIPTS.glob("*.sh"):
        first = script.read_text(encoding="utf-8").splitlines()[0]
        assert first == "#!/bin/sh", script.name
        assert b"\r" not in script.read_bytes(), f"{script.name} has CRLF line endings"


def test_backup_writes_a_verified_checksummed_dump(box: Sandbox) -> None:
    result = box.run("backup.sh")
    assert result.code == 0, result.err
    dump = Path(result.out.strip().splitlines()[-1])
    assert dump.name == "nexora-20260101T000000Z.dump"
    assert dump.read_text(encoding="utf-8") == FAKE_DUMP
    sidecar = Path(f"{dump}.sha256")
    assert sidecar.read_text(encoding="utf-8").split()[1] == dump.name
    assert not list(box.backups.glob("*.partial"))
    if os.name != "nt":
        assert stat.S_IMODE(dump.stat().st_mode) == 0o600
        assert stat.S_IMODE(sidecar.stat().st_mode) == 0o600

    dump_call = result.calls("pg_dump")
    list_call = result.calls("pg_restore --list")
    assert len(dump_call) == 1
    assert len(list_call) == 1
    assert dump_call[0] < list_call[0]  # dumped first, then verified
    assert "--format=custom" in result.log[dump_call[0]]
    assert "exec -T postgres" in result.log[dump_call[0]]


def test_backup_never_puts_secrets_on_a_command_line(box: Sandbox) -> None:
    result = box.run("backup.sh")
    assert result.code == 0
    assert SECRET not in "\n".join(result.log)
    assert SECRET not in result.err
    assert "bootstrap-password-1" not in "\n".join(result.log)


def test_backup_refuses_to_overwrite(box: Sandbox) -> None:
    existing = _make_dump(box, "nexora-20260101T000000Z.dump", "precious")
    result = box.run("backup.sh")
    assert result.code == 73
    assert existing.read_text(encoding="utf-8") == "precious"
    assert not result.log  # nothing was even attempted


@pytest.mark.parametrize(
    ("env", "needle"),
    [
        ({"SHIM_DUMP_FAIL": "1"}, "pg_dump failed"),
        ({"SHIM_DUMP_EMPTY": "1"}, "empty file"),
        ({"SHIM_LIST_FAIL": "1"}, "not readable by pg_restore"),
    ],
)
def test_backup_keeps_nothing_when_the_dump_is_bad(
    box: Sandbox, env: dict[str, str], needle: str
) -> None:
    result = box.run("backup.sh", **env)
    assert result.code == 1
    assert needle in result.err
    assert not list(box.backups.glob("*")), "a bad dump must not be left behind"


def test_backup_retention_keeps_only_the_newest(box: Sandbox) -> None:
    for day in ("20250101", "20250102", "20250103", "20250104"):
        _make_dump(box, f"nexora-{day}T000000Z.dump")
    result = box.run("backup.sh", "--keep", "2")
    assert result.code == 0, result.err
    kept = sorted(p.name for p in box.backups.glob("nexora-*.dump"))
    assert kept == ["nexora-20250104T000000Z.dump", "nexora-20260101T000000Z.dump"]
    assert sorted(p.name for p in box.backups.glob("*.sha256")) == [f"{n}.sha256" for n in kept]


@pytest.mark.parametrize(
    "args", [["--bogus"], ["--keep", "0"], ["--keep", "abc"], ["--dir"], ["--keep"]]
)
def test_backup_usage_errors(box: Sandbox, args: list[str]) -> None:
    result = box.run("backup.sh", *args)
    assert result.code == 64
    assert not result.log


def test_backup_requires_the_env_file(box: Sandbox) -> None:
    box.env_file.unlink()
    assert box.run("backup.sh").code == 66


# ------------------------------------------------------------------------------------ restore


def test_restore_refuses_without_yes_and_touches_nothing(box: Sandbox) -> None:
    dump = _make_dump(box)
    result = box.run("restore.sh", dump.as_posix())
    assert result.code == 64
    assert "--yes" in result.err
    assert not result.log


def test_restore_rejects_missing_unverified_and_corrupt_dumps_before_touching_anything(
    box: Sandbox,
) -> None:
    assert box.run("restore.sh", "--yes", (box.backups / "nope.dump").as_posix()).code == 65

    box.backups.mkdir(exist_ok=True)
    no_sidecar = box.backups / "nexora-x.dump"
    no_sidecar.write_text("data", encoding="utf-8")
    missing = box.run("restore.sh", "--yes", no_sidecar.as_posix())
    assert (missing.code, "unverified" in missing.err) == (65, True)

    dump = _make_dump(box)
    dump.write_text("tampered", encoding="utf-8")  # checksum no longer matches
    tampered = box.run("restore.sh", "--yes", dump.as_posix())
    assert tampered.code == 65
    assert "checksum mismatch" in tampered.err
    assert not tampered.log, "no docker call may happen before the dump is verified"


def test_restore_rejects_a_dump_pg_restore_cannot_read(box: Sandbox) -> None:
    dump = _make_dump(box)
    result = box.run("restore.sh", "--yes", dump.as_posix(), SHIM_LIST_FAIL="1")
    assert result.code == 65
    assert not result.calls(" stop ")
    assert not result.calls("--clean")


def test_restore_runs_in_the_documented_order(box: Sandbox) -> None:
    dump = _make_dump(box)
    result = box.run("restore.sh", "--yes", dump.as_posix())
    assert result.code == 0, result.err
    order = [
        result.calls(" up -d --wait postgres")[0],
        result.calls("pg_restore --list")[0],
        result.calls(" stop web control-plane")[0],
        result.calls("--clean --if-exists --no-owner")[0],
        result.calls("run --rm migrate")[0],
        result.calls(" up -d --wait --remove-orphans")[0],
    ]
    assert order == sorted(order), result.log
    assert f"restored-data:{FAKE_DUMP}" in result.log  # the dump bytes reached pg_restore
    assert "--single-transaction" in result.log[result.calls("--clean")[0]]
    assert SECRET not in "\n".join(result.log)


def test_restore_failure_stops_before_migrations_and_restart(box: Sandbox) -> None:
    dump = _make_dump(box)
    result = box.run("restore.sh", "--yes", dump.as_posix(), SHIM_RESTORE_FAIL="1")
    assert result.code == 1
    assert "database was NOT modified" in result.err
    assert not result.calls("run --rm migrate")
    assert not result.calls(" up -d --wait --remove-orphans")


def test_restore_no_start_leaves_the_stack_down(box: Sandbox) -> None:
    dump = _make_dump(box)
    result = box.run("restore.sh", "--yes", "--no-start", dump.as_posix())
    assert result.code == 0
    assert result.calls("run --rm migrate")
    assert not result.calls(" up -d --wait --remove-orphans")


def test_restore_usage_errors(box: Sandbox) -> None:
    assert box.run("restore.sh", "--yes").code == 64
    assert box.run("restore.sh", "--bogus").code == 64
    assert box.run("restore.sh", "--yes", "a.dump", "b.dump").code == 64


# ------------------------------------------------------------------------------------ upgrade


@pytest.mark.parametrize(
    "tag", ["latest", "stable", "main", ".hidden", "-x", "a b", "../x", "x" * 129]
)
def test_upgrade_refuses_floating_or_malformed_tags(box: Sandbox, tag: str) -> None:
    result = box.run("upgrade.sh", tag)
    assert result.code == 64
    assert not result.log
    assert box.env_tag() == "oldtag1"


def test_upgrade_to_the_current_tag_is_a_no_op(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "oldtag1")
    assert result.code == 0
    assert not result.log


def test_upgrade_happy_path_orders_backup_switch_migrate_up_smoke(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "newtag2")
    assert result.code == 0, result.err
    assert box.env_tag() == "newtag2"
    backups = box.env_backups()
    assert len(backups) == 1
    assert "NEXORA_IMAGE_TAG=oldtag1" in backups[0].read_text(encoding="utf-8")
    assert list(box.backups.glob("nexora-*.dump")), "a database backup was taken"

    positions = [
        result.calls("pg_dump")[0],
        result.calls("run --rm migrate")[0],
        result.calls(" up -d --wait --remove-orphans")[0],
        next(i for i, line in enumerate(result.log) if line.startswith("smoke ")),
    ]
    assert positions == sorted(positions), result.log
    assert not result.calls(" pull"), "NEXORA_SKIP_PULL=1 must skip the pull"
    smoke = next(line for line in result.log if line.startswith("smoke "))
    assert "--username admin" in smoke
    assert "--password-env NEXORA_BOOTSTRAP_ADMIN_PASSWORD" in smoke
    assert SECRET not in "\n".join(result.log)


def test_upgrade_pulls_unless_told_not_to(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "newtag2", NEXORA_SKIP_PULL="0")
    assert result.code == 0
    assert len(result.calls(" pull")) == 1


def test_upgrade_uses_a_service_token_for_the_smoke_test_when_available(box: Sandbox) -> None:
    box.write_env("NEXORA_SMOKE_TOKEN=nxt_some_service_token_value\n")
    result = box.run("upgrade.sh", "newtag2")
    assert result.code == 0
    smoke = next(line for line in result.log if line.startswith("smoke "))
    assert "--token-env NEXORA_SMOKE_TOKEN" in smoke
    assert "nxt_some_service_token_value" not in smoke  # only the variable NAME is passed


def test_upgrade_no_backup_skips_the_dump(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "--no-backup", "newtag2")
    assert result.code == 0
    assert not result.calls("pg_dump")


def test_failed_backup_aborts_before_anything_changes(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "newtag2", SHIM_DUMP_FAIL="1")
    assert result.code == 1
    assert "nothing was changed" in result.err
    assert box.env_tag() == "oldtag1"
    assert not box.env_backups()
    assert not result.calls("run --rm migrate")
    assert not result.calls(" up -d")


@pytest.mark.parametrize(
    "failure",
    [
        {"SHIM_MIGRATE_FAIL": "1"},
        {"SHIM_UP_FAIL_ONCE": "1"},
        {"SHIM_SMOKE_FAIL_FIRST": "1"},
        {"SHIM_PULL_FAIL": "1", "NEXORA_SKIP_PULL": "0"},
    ],
    ids=["migrate", "up", "smoke", "pull"],
)
def test_any_failure_after_the_switch_rolls_back_to_the_previous_tag(
    box: Sandbox, failure: dict[str, str]
) -> None:
    result = box.run("upgrade.sh", "newtag2", **failure)
    assert result.code == 1, result.err
    assert "ROLLED BACK to oldtag1" in result.err
    assert box.env_tag() == "oldtag1"  # restored
    assert len(box.env_backups()) == 1
    assert "NEXORA_IMAGE_TAG=oldtag1" in box.env_backups()[0].read_text(encoding="utf-8")
    # the rollback re-ups the stack on the previous tag
    assert result.calls(" up -d --wait --remove-orphans")
    # no database restore is ever attempted automatically
    assert not result.calls("--clean")


def test_rollback_runs_after_the_failure_and_is_verified(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "newtag2", SHIM_SMOKE_FAIL_FIRST="1")
    smoke_runs = [i for i, line in enumerate(result.log) if line.startswith("smoke ")]
    ups = result.calls(" up -d --wait --remove-orphans")
    assert len(smoke_runs) == 2  # once for the failed upgrade, once to verify the rollback
    assert len(ups) == 2
    assert ups[0] < smoke_runs[0] < ups[1] < smoke_runs[1]


def test_a_failing_rollback_is_reported_distinctly(box: Sandbox) -> None:
    result = box.run("upgrade.sh", "newtag2", SHIM_UP_ALWAYS_FAIL="1")
    assert result.code == 2
    assert "ROLLBACK" in result.err
    assert "manual action required" in result.err
    assert box.env_tag() == "oldtag1"


def test_env_file_without_a_tag_is_an_error_and_is_not_modified(box: Sandbox) -> None:
    box.env_file.write_text("NEXORA_POSTGRES_PASSWORD=x\n", encoding="utf-8")
    before = box.env_file.read_text(encoding="utf-8")
    assert box.run("upgrade.sh", "newtag2").code == 66
    assert box.env_file.read_text(encoding="utf-8") == before


def test_upgrade_usage_errors(box: Sandbox) -> None:
    assert box.run("upgrade.sh").code == 64
    assert box.run("upgrade.sh", "--bogus", "t").code == 64
    assert box.run("upgrade.sh", "a", "b").code == 64
    assert box.run("upgrade.sh", "--backup-dir").code == 64
