"""A fake schwab-py client that serves synthetic fixtures. No network."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


@dataclass
class FakeResponse:
    payload: Any
    status_code: int = 200

    def json(self) -> Any:
        return self.payload


class FakeSchwabClient:
    """Mimics the read methods of ``schwab.client.Client`` and records calls."""

    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def _respond(self, name: str, fixture: str, *args: Any, **kwargs: Any) -> FakeResponse:
        self.calls.append((name, args, kwargs))
        return FakeResponse(load_fixture(fixture), self.status_code)

    def get_account_numbers(self) -> FakeResponse:
        return self._respond("get_account_numbers", "account_numbers.json")

    def get_accounts(self, *, fields: Any = None) -> FakeResponse:
        return self._respond("get_accounts", "accounts.json", fields=fields)

    def get_transactions(self, account_hash: str, **kwargs: Any) -> FakeResponse:
        return self._respond("get_transactions", "transactions.json", account_hash, **kwargs)

    def get_quotes(self, symbols: Any) -> FakeResponse:
        return self._respond("get_quotes", "quotes.json", symbols)

    def get_price_history_every_day(self, symbol: str, **kwargs: Any) -> FakeResponse:
        return self._respond("get_price_history_every_day", "price_history.json", symbol, **kwargs)

    def get_instruments(self, symbols: Any, projection: Any) -> FakeResponse:
        return self._respond("get_instruments", "instruments.json", symbols, projection)

    def get_market_hours(self, markets: Any, **kwargs: Any) -> FakeResponse:
        return self._respond("get_market_hours", "market_hours.json", markets, **kwargs)
