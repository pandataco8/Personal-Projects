from __future__ import annotations

from copy import deepcopy
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from models.ips import Policy, PolicyError, load_policy

EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "ips.example.yaml"


def example_dict() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(EXAMPLE.read_text())
    return data


def options_dict() -> dict[str, Any]:
    """An options-enabled synthetic policy (puts and calls, 24 months, both accounts)."""
    data = example_dict()
    data["holdings"]["target_allocation"] = "none"
    data["holdings"]["concentration_limits"] = "none"
    data["options"]["allowed_strategies"] = ["cash_secured_put", "covered_call"]
    data["options"]["max_expiration_months"] = 24
    data["options"]["accounts"] = ["taxable", "roth_ira"]
    return data


def test_example_policy_loads() -> None:
    policy = load_policy(EXAMPLE)
    assert policy.holdings.target_allocation == {
        "us_stocks": Decimal(60),
        "international_stocks": Decimal(30),
        "bonds": Decimal(5),
        "cash": Decimal(5),
    }
    assert not policy.options.enabled
    assert policy.contributions.order == ("roth_ira", "taxable")
    assert policy.alerts.holding_daily_drop_pct == Decimal(10)
    assert policy.tax.wash_sale_warnings
    assert policy.tax.harvest_min_loss_usd is None  # disabled in the example
    assert policy.schedule.weekly_memo_day == "sunday"
    assert policy.schedule.weekly_memo_time == time(18, 0)


def test_options_policy_and_none_limits() -> None:
    policy = Policy.from_dict(options_dict())
    assert policy.options.allowed_strategies == {"cash_secured_put", "covered_call"}
    assert policy.options.max_expiration_months == 24
    assert policy.holdings.concentration_limits is None
    assert policy.holdings.target_allocation is None


def _broken(path: list[str], value: Any) -> dict[str, Any]:
    data = deepcopy(options_dict())
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (["options", "allowed_strategies"], ["naked_call"], "only"),
        (["options", "allowed_strategies"], ["long_call"], "only"),
        (["options", "min_put_cash_coverage_pct"], 50, "100%"),
        (["options", "max_expiration_months"], 60, "between 1 and 36"),
        (["options", "accounts"], ["margin"], "unknown account"),
        (["tax", "wash_sale_warnings"], False, "must be true"),
        (["alerts", "framing"], "sell_signal", "never a sell signal"),
        (["alerts", "holding_daily_drop_pct"], 150, "percentage"),
        (["schedule", "weekly_memo"], {"day": "funday"}, "weekly_memo.day"),
        (["schedule", "monthly_report"], {"day_of_month": 31}, "1-28"),
        (["version"], 2, "version"),
    ],
)
def test_invalid_policies_rejected(path: list[str], value: Any, message: str) -> None:
    with pytest.raises(PolicyError, match=message):
        Policy.from_dict(_broken(path, value))


def test_unknown_keys_rejected() -> None:
    data = options_dict()
    data["options"]["alow_naked_calls"] = True  # typo-shaped key must not be ignored
    with pytest.raises(PolicyError, match="unknown keys"):
        Policy.from_dict(data)
    data = options_dict()
    data["extras"] = {}
    with pytest.raises(PolicyError, match="unknown top-level"):
        Policy.from_dict(data)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(PolicyError, match="not found"):
        load_policy(tmp_path / "nope.yaml")
