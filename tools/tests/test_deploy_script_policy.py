"""Policy for deploy/compose/scripts (static) and the shellcheck step of tools/checks/deploy.py."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "nexora_check_deploy_scripts", REPO / "tools" / "checks" / "deploy.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


deploy = _load()


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for sub in ("deploy", "infra/docker"):
        shutil.copytree(REPO / sub, tmp_path / sub)
    return tmp_path


def _problems(tree: Path) -> list[str]:
    result: list[str] = deploy.run(tree)
    return result


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8", newline="\n")


def test_missing_script_is_reported(tree: Path) -> None:
    (tree / "deploy/compose/scripts/restore.sh").unlink()
    assert any("restore.sh is missing" in p for p in _problems(tree))


@pytest.mark.parametrize(
    ("needle", "injected"),
    [
        ("docker system prune", "docker system prune -af --volumes"),
        ("docker ... prune", "docker volume prune -f"),
        ("compose down with volume removal", "docker compose down -v"),
        ("compose down with volume removal", "docker compose down --volumes"),
        ("rm -rf /", "rm -rf /"),
        ("bash-only", "[[ -n $x ]] && true"),
    ],
)
def test_destructive_or_non_posix_commands_are_rejected(
    tree: Path, needle: str, injected: str
) -> None:
    _append(tree / "deploy/compose/scripts/upgrade.sh", f"\n{injected}\n")
    assert any(needle in p for p in _problems(tree)), _problems(tree)


def test_comments_may_mention_forbidden_commands(tree: Path) -> None:
    _append(tree / "deploy/compose/scripts/upgrade.sh", "\n# never run docker system prune here\n")
    assert _problems(tree) == []


def test_scripts_must_be_posix_sh_with_set_eu(tree: Path) -> None:
    path = tree / "deploy/compose/scripts/backup.sh"
    original = path.read_text(encoding="utf-8")
    path.write_text(original.replace("#!/bin/sh", "#!/usr/bin/env bash", 1), encoding="utf-8")
    assert any("first line must be" in p for p in _problems(tree))
    path.write_text(original.replace("set -eu", "set -u", 1), encoding="utf-8")
    assert any("must run with 'set -eu'" in p for p in _problems(tree))


def test_restore_must_keep_the_explicit_confirmation(tree: Path) -> None:
    path = tree / "deploy/compose/scripts/restore.sh"
    path.write_text(path.read_text(encoding="utf-8").replace("--yes", "--force"), encoding="utf-8")
    assert any("restore.sh must require an explicit --yes" in p for p in _problems(tree))


def test_crlf_scripts_are_rejected(tree: Path) -> None:
    path = tree / "deploy/compose/scripts/lib.sh"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert any("CRLF" in p for p in _problems(tree))


def test_shellcheck_step_passes_the_right_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_exec(label: str, argv: list[str], **_: object) -> tuple[str, str, list[str]]:
        seen.append(argv)
        return (label, "pass", [])

    monkeypatch.setattr(deploy, "_find_tool", lambda name: f"/fake/{name}")
    monkeypatch.setattr(deploy, "_exec", fake_exec)
    step = deploy._shellcheck_step(REPO)
    assert step[1] == "pass"
    assert seen[0][:4] == ["/fake/shellcheck", "-x", "-s", "sh"]
    assert {"backup.sh", "restore.sh", "upgrade.sh", "lib.sh"} <= set(seen[0][4:])


def test_shellcheck_findings_fail_the_step(tmp_path: Path) -> None:
    if deploy._find_tool("shellcheck") is None:
        pytest.skip("shellcheck is not installed")
    bad = tmp_path / "bad" / "deploy/compose/scripts"
    bad.mkdir(parents=True)
    (bad / "bad.sh").write_text("#!/bin/sh\nset -eu\nrm $1\n", encoding="utf-8", newline="\n")
    step = deploy._shellcheck_step(tmp_path / "bad")
    assert step[1] == "fail"
    assert any("SC2086" in line for line in step[2])

    good = tmp_path / "good" / "deploy/compose/scripts"
    good.mkdir(parents=True)
    (good / "ok.sh").write_text('#!/bin/sh\nset -eu\nrm -- "$1"\n', encoding="utf-8", newline="\n")
    assert deploy._shellcheck_step(tmp_path / "good")[1] == "pass"


def test_shellcheck_step_without_scripts_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "deploy/compose/scripts").mkdir(parents=True)
    monkeypatch.setattr(deploy, "_find_tool", lambda name: f"/fake/{name}")
    assert deploy._shellcheck_step(tmp_path)[1] == "fail"


def test_find_tool_falls_back_to_the_interpreter_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    fake = tmp_path / "shellcheck"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(deploy.sys, "executable", str(tmp_path / "python"))
    assert deploy._find_tool("shellcheck") == str(fake)
    assert deploy._find_tool("no-such-tool-xyz") is None
