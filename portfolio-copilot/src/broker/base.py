"""The broker interface every adapter implements.

The interface is deliberately read-only. Order staging, if it is ever built,
lives in a separate module behind its own interface and feature flag; it is
never added here.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol, runtime_checkable

from models.portfolio import Account, Candle, Instrument, MarketHours, Quote, Transaction


@runtime_checkable
class Broker(Protocol):
    def get_accounts(self) -> list[Account]:
        """All linked accounts with balances and positions."""
        ...

    def get_transactions(
        self, account_alias: str, start: datetime, end: datetime
    ) -> list[Transaction]: ...

    def get_quotes(self, symbols: Sequence[str]) -> dict[str, Quote]: ...

    def get_daily_history(self, symbol: str, start: datetime, end: datetime) -> list[Candle]: ...

    def get_instruments(self, symbols: Sequence[str]) -> list[Instrument]: ...

    def get_market_hours(self, day: date) -> MarketHours: ...
