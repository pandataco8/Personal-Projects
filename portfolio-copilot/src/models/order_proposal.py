"""Order proposals: structured trade ideas that are DATA ONLY.

In the current read-only phase a proposal is formatted into a message for the
owner to enter by hand in the broker's app. Nothing in this module (or anywhere
in the read-only code path) can send an order.

Option proposals are limited, by construction, to the two approved strategies:
sell-to-open cash-secured puts and covered calls, and buy-to-close of those.
A roll is two proposals (close + open) linked by ``linked_proposal_id``.
"""

from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from models.ips import OptionsPolicy

SHARES_PER_CONTRACT = 100


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    LIMIT = "limit"
    MARKET = "market"


class TimeInForce(StrEnum):
    DAY = "day"
    GTC = "gtc"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AssetKind(StrEnum):
    EQUITY = "equity"  # stocks, ETFs, funds
    OPTION = "option"


class OptionRight(StrEnum):
    PUT = "put"
    CALL = "call"


class PositionEffect(StrEnum):
    OPEN = "open"
    CLOSE = "close"


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class OrderProposal:
    account_alias: str
    symbol: str  # the stock/ETF; for options, the underlying
    side: Side
    rationale: str
    main_risk: str
    what_would_change_view: str
    confidence: float
    risk: Risk = Risk.MEDIUM
    quantity: Decimal | None = None
    dollar_amount: Decimal | None = None
    order_type: OrderType = OrderType.LIMIT
    limit_price: Decimal | None = None  # for options: premium per share
    time_in_force: TimeInForce = TimeInForce.DAY
    # Option fields (asset == OPTION only)
    asset: AssetKind = AssetKind.EQUITY
    option_right: OptionRight | None = None
    strike: Decimal | None = None
    expiration: date | None = None
    contracts: int | None = None
    position_effect: PositionEffect | None = None
    available_cash: Decimal | None = None  # shown for cash-secured puts
    shares_owned: Decimal | None = None  # shown for covered calls
    linked_proposal_id: str | None = None  # pairs the two halves of a roll
    proposal_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not self.symbol or not self.symbol.strip():
            raise ValueError("symbol is required")
        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        for name in ("rationale", "main_risk", "what_would_change_view"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        if self.order_type is OrderType.LIMIT and (
            self.limit_price is None or self.limit_price <= 0
        ):
            raise ValueError("limit orders need a positive limit_price")
        if self.asset is AssetKind.OPTION:
            self._validate_option()
        else:
            self._validate_equity()

    def _validate_equity(self) -> None:
        option_fields = (
            self.option_right,
            self.strike,
            self.expiration,
            self.contracts,
            self.position_effect,
        )
        if any(v is not None for v in option_fields):
            raise ValueError("option fields are only allowed when asset is OPTION")
        if (self.quantity is None) == (self.dollar_amount is None):
            raise ValueError("set exactly one of quantity or dollar_amount")
        size = self.quantity if self.quantity is not None else self.dollar_amount
        if size is not None and size <= 0:
            raise ValueError("size must be positive")

    def _validate_option(self) -> None:
        if self.quantity is not None or self.dollar_amount is not None:
            raise ValueError("option proposals use contracts, not quantity or dollar_amount")
        if self.option_right is None or self.position_effect is None:
            raise ValueError("option proposals need option_right and position_effect")
        if self.contracts is None or self.contracts < 1:
            raise ValueError("contracts must be at least 1")
        if self.strike is None or self.strike <= 0:
            raise ValueError("strike must be positive")
        if self.expiration is None or self.expiration <= self.created_at.date():
            raise ValueError("expiration must be in the future")
        if self.order_type is not OrderType.LIMIT:
            raise ValueError("option proposals must be limit orders")
        allowed = {(Side.SELL, PositionEffect.OPEN), (Side.BUY, PositionEffect.CLOSE)}
        if (self.side, self.position_effect) not in allowed:
            raise ValueError(
                "only sell-to-open (cash-secured put / covered call) or buy-to-close is allowed"
            )
        if self.position_effect is PositionEffect.OPEN:
            if self.option_right is OptionRight.PUT:
                if self.available_cash is None or self.available_cash < self.assignment_cost:
                    raise ValueError("a cash-secured put must show cash covering full assignment")
            elif self.shares_owned is None or self.shares_owned < self.shares_covered:
                raise ValueError("a covered call must show 100 owned shares per contract")

    @property
    def shares_covered(self) -> int:
        return (self.contracts or 0) * SHARES_PER_CONTRACT

    @property
    def assignment_cost(self) -> Decimal:
        """Cash needed if a put is assigned (strike x 100 x contracts)."""
        return (self.strike or Decimal(0)) * self.shares_covered

    @property
    def premium_total(self) -> Decimal:
        return (self.limit_price or Decimal(0)) * self.shares_covered

    @property
    def strategy(self) -> str | None:
        if self.asset is not AssetKind.OPTION:
            return None
        return "cash_secured_put" if self.option_right is OptionRight.PUT else "covered_call"

    def to_message(self) -> str:
        """Plain-text instructions for the owner to enter the order manually."""
        head, order_lines = (
            self._option_lines() if self.asset is AssetKind.OPTION else self._equity_lines()
        )
        lines = [head, *order_lines]
        if self.linked_proposal_id:
            lines.append(f"Part of a roll with proposal {self.linked_proposal_id[:8]}.")
        lines += [
            f"Why: {self.rationale}",
            f"Main risk ({self.risk.value}): {self.main_risk}",
            f"What would change the view: {self.what_would_change_view}",
            f"Confidence: {self.confidence:.0%}",
            "_Enter by hand in the Schwab app if you agree. "
            "Decision support only, not financial advice._",
        ]
        return "\n".join(lines)

    def _equity_lines(self) -> tuple[str, list[str]]:
        size = (
            f"{self.quantity} shares"
            if self.quantity is not None
            else f"${self.dollar_amount:,.2f} worth"
        )
        price = (
            f"limit ${self.limit_price:,.2f}"
            if self.order_type is OrderType.LIMIT and self.limit_price is not None
            else "market"
        )
        head = (
            f"**Proposal ({self.account_alias}): {self.side.value.upper()} "
            f"{size} of {self.symbol}**"
        )
        return head, [f"Order: {price}, {self.time_in_force.value.upper()}"]

    def _option_lines(self) -> tuple[str, list[str]]:
        assert self.option_right and self.position_effect and self.expiration
        action = f"{self.side.value.upper()} TO {self.position_effect.value.upper()}"
        contract = (
            f"{self.contracts} x {self.symbol} {self.expiration:%d %b %Y} "
            f"${self.strike:,.2f} {self.option_right.value.upper()}"
        )
        flow = "credit" if self.side is Side.SELL else "debit"
        lines = [
            f"Order: limit ${self.limit_price:,.2f} per share {flow} "
            f"(${self.premium_total:,.2f} total), {self.time_in_force.value.upper()}"
        ]
        if self.position_effect is PositionEffect.OPEN:
            if self.option_right is OptionRight.PUT:
                lines.append(
                    f"If assigned: you buy {self.shares_covered} shares for "
                    f"${self.assignment_cost:,.2f} (cash available ${self.available_cash:,.2f})"
                )
            else:
                lines.append(
                    f"If assigned: you sell {self.shares_covered} shares at "
                    f"${self.strike:,.2f} (you own {self.shares_owned})"
                )
        return f"**Proposal ({self.account_alias}): {action} {contract}**", lines


def policy_violations(
    proposal: OrderProposal, options: OptionsPolicy, account_kind: str
) -> list[str]:
    """Reasons an option proposal breaks the IPS (empty list = allowed)."""
    if proposal.asset is not AssetKind.OPTION:
        return []
    problems: list[str] = []
    if proposal.strategy not in options.allowed_strategies:
        problems.append(f"{proposal.strategy} is not an allowed strategy")
    if account_kind not in options.accounts:
        problems.append(f"options are not allowed in {account_kind} accounts")
    if proposal.position_effect is PositionEffect.OPEN:
        assert proposal.expiration is not None
        latest = add_months(proposal.created_at.date(), options.max_expiration_months)
        if proposal.expiration > latest:
            problems.append(
                f"expiration {proposal.expiration} is more than "
                f"{options.max_expiration_months} months out"
            )
        if proposal.option_right is OptionRight.PUT and proposal.available_cash is not None:
            required = proposal.assignment_cost * options.min_put_cash_coverage_pct / 100
            if proposal.available_cash < required:
                problems.append("cash coverage is below the policy minimum")
    return problems
