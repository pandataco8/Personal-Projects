"""Checks on deployment files: portable, read-only commands, safe permissions."""

from __future__ import annotations

import configparser
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UNITS = ROOT / "deploy" / "systemd"
INSTALL = ROOT / "deploy" / "install.sh"
ALLOWED_COMMANDS = {"snapshot", "login-check", "analyze", "weekly-memo", "monthly-report"}


def unit(name: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read(UNITS / name)
    return parser


SERVICES = sorted(p.name for p in UNITS.glob("*.service"))
TIMERS = sorted(p.name for p in UNITS.glob("*.timer"))


def test_every_service_has_a_timer() -> None:
    assert [s.removesuffix(".service") for s in SERVICES] == [
        t.removesuffix(".timer") for t in TIMERS
    ]


@pytest.mark.parametrize("name", SERVICES)
def test_services_are_portable_and_owner_only(name: str) -> None:
    service = unit(name)["Service"]
    assert service["WorkingDirectory"] == "@PROJECT_DIR@"
    assert service["ExecStart"].startswith("@PROJECT_DIR@/.venv/bin/python src/cli.py ")
    assert service["UMask"] == "0077"
    text = (UNITS / name).read_text()
    assert "/home/" not in text and "/Users/" not in text


@pytest.mark.parametrize("name", SERVICES)
def test_services_only_run_read_only_commands(name: str) -> None:
    lines = [
        line.split("=", 1)[1]
        for line in (UNITS / name).read_text().splitlines()
        if line.startswith("ExecStart=")
    ]
    assert lines
    for line in lines:
        args = line.split()
        assert args[args.index("src/cli.py") + 1] in ALLOWED_COMMANDS


@pytest.mark.parametrize("name", TIMERS)
def test_timers_use_eastern_time(name: str) -> None:
    timer = unit(name)["Timer"]
    assert timer["OnCalendar"].endswith("America/New_York")
    assert timer["Persistent"] == "true"


def test_install_script_is_valid_bash_and_executable() -> None:
    subprocess.run(["bash", "-n", str(INSTALL)], check=True)
    assert INSTALL.stat().st_mode & 0o100


def test_install_script_tightens_permissions() -> None:
    text = INSTALL.read_text()
    assert "chmod 600 .env" in text
    assert "chmod 700 private" in text
    assert "set -euo pipefail" in text


def test_install_script_lists_every_unit() -> None:
    text = INSTALL.read_text()
    for path in UNITS.iterdir():
        assert path.name in text, f"{path.name} missing from install.sh"
