"""Broker-neutral portfolio data types.

Every broker adapter converts its raw API responses into these types, so the
rest of the system (signals, agents, notifications) never sees broker-specific
JSON. Money is ``Decimal`` to avoid float rounding in tax and cash math.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class AccountKind(StrEnum):
    TAXABLE = "taxable"
    ROTH_IRA = "roth_ira"
    TRADITIONAL_IRA = "traditional_ira"
    UNKNOWN = "unknown"

    @property
    def is_tax_advantaged(self) -> bool:
        return self in (AccountKind.ROTH_IRA, AccountKind.TRADITIONAL_IRA)


@dataclass(frozen=True)
class Position:
    symbol: str
    asset_type: str
    quantity: Decimal
    average_price: Decimal
    market_value: Decimal
    day_pnl: Decimal = Decimal("0")
    description: str | None = None

    @property
    def cost_basis(self) -> Decimal:
        return self.quantity * self.average_price

    @property
    def unrealized_pnl(self) -> Decimal:
        return self.market_value - self.cost_basis


@dataclass(frozen=True)
class Balances:
    cash: Decimal
    liquidation_value: Decimal
    money_market: Decimal = Decimal("0")


@dataclass(frozen=True)
class Account:
    """One brokerage account. ``masked_number`` is always last-4 masked."""

    alias: str
    masked_number: str
    kind: AccountKind
    balances: Balances
    positions: tuple[Position, ...] = field(default_factory=tuple)

    @property
    def invested_value(self) -> Decimal:
        return sum((p.market_value for p in self.positions), Decimal("0"))


@dataclass(frozen=True)
class Quote:
    """A price. After the close, ``last`` and the changes are the official 4:00 PM
    regular-session figures when the broker provides them (``at_close``), so
    after-hours trades don't move daily values or alerts. ``close`` is the
    previous session's close."""

    symbol: str
    last: Decimal
    close: Decimal
    net_change: Decimal
    net_percent_change: Decimal
    high_52w: Decimal | None = None
    low_52w: Decimal | None = None
    at_close: bool = False  # last/net_change are regular-session figures


@dataclass(frozen=True)
class Candle:
    at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


@dataclass(frozen=True)
class Transaction:
    activity_id: str
    account_alias: str
    type: str
    time: datetime
    net_amount: Decimal
    symbol: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    description: str | None = None


@dataclass(frozen=True)
class Instrument:
    symbol: str
    asset_type: str
    description: str | None = None
    cusip: str | None = None
    exchange: str | None = None


@dataclass(frozen=True)
class MarketHours:
    market: str
    day: date
    is_open: bool
    regular_start: datetime | None = None
    regular_end: datetime | None = None
