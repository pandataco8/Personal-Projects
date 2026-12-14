"""Guardrails for the read-only phase (see CLAUDE.md).

These tests fail if:
- any module other than ``src/broker/schwab_readonly.py`` imports ``schwab``;
- order-placement code appears anywhere in ``src/``;
- the config would allow ``ORDERS_ENABLED=true``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
READONLY_WRAPPER = SRC / "broker" / "schwab_readonly.py"

# schwab-py order APIs and helpers, plus generic order verbs.
FORBIDDEN_NAMES = re.compile(
    r"\b("
    r"place_order|replace_order|cancel_order|preview_order|get_order|get_orders_for_account"
    r"|get_orders_for_all_linked_accounts|OrderBuilder|OrderType\.STOP"
    r"|equity_buy_\w+|equity_sell_\w+|option_buy_\w+|option_sell_\w+"
    r"|first_triggers_second|one_cancels_other|bull_call_vertical\w*|bear_put_vertical\w*"
    r")\b"
)
FORBIDDEN_MODULES = ("schwab.orders", "schwab.contrib.orders")
ORDER_HTTP = re.compile(r"\b(post|put|delete)\b[^\n]*/orders", re.IGNORECASE)


def python_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_src_has_python_files() -> None:
    assert READONLY_WRAPPER in python_files()


@pytest.mark.parametrize("path", python_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_only_wrapper_imports_schwab(path: Path) -> None:
    schwab_imports = {m for m in imported_modules(path) if m == "schwab" or m.startswith("schwab.")}
    if path == READONLY_WRAPPER:
        assert not schwab_imports & set(FORBIDDEN_MODULES)
        assert not any(m.startswith("schwab.orders") for m in schwab_imports)
    else:
        assert not schwab_imports, f"{path} must not import schwab"


@pytest.mark.parametrize("path", python_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_no_order_placement_code(path: Path) -> None:
    text = path.read_text()
    assert not FORBIDDEN_NAMES.search(text), f"order API name found in {path}"
    assert not ORDER_HTTP.search(text), f"order HTTP call found in {path}"


def test_order_staging_module_absent() -> None:
    assert not (SRC / "broker" / "schwab_orders.py").exists()


def test_orders_enabled_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import Settings

    monkeypatch.setenv("SCHWAB_APP_KEY", "x")
    monkeypatch.setenv("SCHWAB_APP_SECRET", "y")
    monkeypatch.setenv("ORDERS_ENABLED", "true")
    with pytest.raises(RuntimeError, match="read-only"):
        Settings.from_env(env_file=None)


def test_settings_repr_hides_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import Settings

    monkeypatch.setenv("SCHWAB_APP_KEY", "key-should-not-print")
    monkeypatch.setenv("SCHWAB_APP_SECRET", "secret-should-not-print")
    monkeypatch.delenv("ORDERS_ENABLED", raising=False)
    shown = repr(Settings.from_env(env_file=None))
    assert "should-not-print" not in shown
