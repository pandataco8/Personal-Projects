from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from models.ips import Policy
from models.order_proposal import (
    AssetKind,
    OptionRight,
    OrderProposal,
    OrderType,
    PositionEffect,
    Side,
    policy_violations,
)
from test_ips import options_dict


def make(**overrides: Any) -> OrderProposal:
    fields: dict[str, Any] = {
        "account_alias": "Roth",
        "symbol": " fakeetf ",
        "side": Side.BUY,
        "quantity": Decimal("3"),
        "limit_price": Decimal("101.25"),
        "rationale": "Monthly contribution toward target mix.",
        "main_risk": "Short-term volatility.",
        "what_would_change_view": "A change in the target allocation.",
        "confidence": 0.7,
    }
    fields.update(overrides)
    return OrderProposal(**fields)


def test_defaults_to_limit_day_order_and_normalises_symbol() -> None:
    p = make()
    assert p.symbol == "FAKEETF"
    assert p.order_type is OrderType.LIMIT
    assert len(p.proposal_id) == 32


@pytest.mark.parametrize(
    "overrides",
    [
        {"limit_price": None},
        {"quantity": None},
        {"dollar_amount": Decimal("100")},
        {"quantity": Decimal("-1")},
        {"confidence": 1.5},
        {"rationale": "  "},
        {"symbol": ""},
    ],
)
def test_invalid_proposals_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        make(**overrides)


def test_message_has_required_parts_and_disclaimer() -> None:
    msg = make(quantity=None, dollar_amount=Decimal("500")).to_message()
    assert "BUY $500.00 worth of FAKEETF" in msg
    assert "limit $101.25" in msg
    assert "Main risk" in msg and "What would change the view" in msg
    assert "not financial advice" in msg


# -- option proposals -------------------------------------------------------------

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
OPTIONS = Policy.from_dict(options_dict()).options


def option(**overrides: Any) -> OrderProposal:
    fields: dict[str, Any] = {
        "account_alias": "Roth",
        "symbol": "FAKEETF",
        "side": Side.SELL,
        "asset": AssetKind.OPTION,
        "option_right": OptionRight.PUT,
        "position_effect": PositionEffect.OPEN,
        "strike": Decimal("50"),
        "expiration": date(2027, 6, 18),
        "contracts": 2,
        "limit_price": Decimal("4.10"),
        "available_cash": Decimal("10000"),
        "rationale": "Willing to own at 50.",
        "main_risk": "Assignment after a large drop.",
        "what_would_change_view": "Fundamentals deteriorate.",
        "confidence": 0.6,
        "created_at": NOW,
    }
    fields.update(overrides)
    return OrderProposal(**fields)


def test_cash_secured_put_message() -> None:
    p = option()
    assert p.strategy == "cash_secured_put"
    assert p.assignment_cost == Decimal("10000")
    msg = p.to_message()
    assert "SELL TO OPEN 2 x FAKEETF 18 Jun 2027 $50.00 PUT" in msg
    assert "limit $4.10 per share credit ($820.00 total)" in msg
    assert "you buy 200 shares for $10,000.00" in msg
    assert "not financial advice" in msg


def test_covered_call_and_buy_to_close() -> None:
    call = option(option_right=OptionRight.CALL, available_cash=None, shares_owned=Decimal("200"))
    assert call.strategy == "covered_call"
    assert "you sell 200 shares at $50.00" in call.to_message()
    close = option(
        side=Side.BUY,
        position_effect=PositionEffect.CLOSE,
        available_cash=None,
        linked_proposal_id="abcdef1234567890",
    )
    msg = close.to_message()
    assert "BUY TO CLOSE" in msg and "debit" in msg and "roll with proposal abcdef12" in msg


@pytest.mark.parametrize(
    "overrides",
    [
        {"side": Side.BUY},  # buying an option to open
        {"position_effect": PositionEffect.CLOSE},  # sell-to-close (never long options)
        {"available_cash": Decimal("9999.99")},  # put not fully cash-secured
        {"available_cash": None},  # put coverage not shown
        {
            "option_right": OptionRight.CALL,
            "available_cash": None,
            "shares_owned": Decimal("150"),
        },  # naked/partly covered call
        {"order_type": OrderType.MARKET, "limit_price": None},
        {"contracts": 0},
        {"expiration": date(2026, 12, 1)},  # already expired
        {"quantity": Decimal("1")},
        {"strike": Decimal("0")},
    ],
)
def test_invalid_option_proposals_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        option(**overrides)


def test_equity_proposal_cannot_carry_option_fields() -> None:
    with pytest.raises(ValueError, match="only allowed when asset is OPTION"):
        make(strike=Decimal("50"))


def test_policy_allows_compliant_option() -> None:
    assert policy_violations(option(), OPTIONS, "roth_ira") == []
    assert policy_violations(make(), OPTIONS, "taxable") == []  # equities pass through


def test_policy_expiration_limit_is_24_months() -> None:
    ok = option(expiration=date(2028, 12, 11))
    too_far = option(expiration=date(2028, 12, 12))
    assert policy_violations(ok, OPTIONS, "taxable") == []
    assert "more than 24 months" in policy_violations(too_far, OPTIONS, "taxable")[0]


def test_policy_account_and_strategy_checks() -> None:
    assert (
        "not allowed in traditional_ira"
        in policy_violations(option(), OPTIONS, "traditional_ira")[0]
    )
    no_options = Policy.from_dict({**options_dict(), "options": {
        **options_dict()["options"], "allowed_strategies": []}}).options  # fmt: skip
    assert "not an allowed strategy" in policy_violations(option(), no_options, "roth_ira")[0]
