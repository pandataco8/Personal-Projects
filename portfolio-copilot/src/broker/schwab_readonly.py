"""Read-only access to Schwab via schwab-py.

This is the ONLY module allowed to import ``schwab``. It exposes reads only:
accounts/balances, positions, transactions, quotes, price history,
instruments and market hours. It has no order methods, and the underlying
client is kept private so callers cannot reach order endpoints through it.

Account hashes (Schwab's opaque account IDs) stay inside this module; callers
refer to accounts by alias, and full account numbers are never returned.
"""

from __future__ import annotations

import json
import time
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from broker.masking import mask_account_number
from models.portfolio import (
    Account,
    AccountKind,
    Balances,
    Candle,
    Instrument,
    MarketHours,
    Position,
    Quote,
    Transaction,
)
from observability import runlog

TOKEN_LIFETIME_DAYS = 7
MAX_TRANSACTION_WINDOW = timedelta(days=365)
LABEL_DIGITS = 3  # accounts are labelled by the last 3 digits of their number


class SchwabError(RuntimeError):
    """A Schwab API call failed. Messages never include account numbers."""


class _Response(Protocol):
    status_code: int

    def json(self) -> Any: ...


class ReadOnlySchwabClient(Protocol):
    """The subset of ``schwab.client.Client`` this wrapper is allowed to use."""

    def get_account_numbers(self) -> _Response: ...
    def get_accounts(self, *, fields: Any = None) -> _Response: ...
    def get_transactions(
        self, account_hash: str, *, start_date: datetime, end_date: datetime
    ) -> _Response: ...
    def get_quotes(self, symbols: Sequence[str]) -> _Response: ...
    def get_price_history_every_day(
        self, symbol: str, *, start_datetime: datetime, end_datetime: datetime
    ) -> _Response: ...
    def get_instruments(self, symbols: Sequence[str], projection: Any) -> _Response: ...
    def get_market_hours(self, markets: Any, *, date: date) -> _Response: ...


@dataclass(frozen=True)
class AccountLabel:
    kind: AccountKind
    alias: str


def parse_account_labels(spec: str) -> dict[str, AccountLabel]:
    """Parse ``"123:taxable:Brokerage,456:roth_ira:Roth"`` keyed by last 3 digits.

    Schwab's API does not say whether an account is a Roth IRA, so the owner
    labels accounts by the last three digits of the account number in ``.env``.
    """
    labels: dict[str, AccountLabel] = {}
    for raw in filter(None, (part.strip() for part in spec.split(","))):
        pieces = [p.strip() for p in raw.split(":")]
        if len(pieces) not in (2, 3) or len(pieces[0]) != LABEL_DIGITS or not pieces[0].isdigit():
            raise ValueError("account labels must look like 'last3:kind[:alias]'")
        suffix, kind_raw = pieces[0], pieces[1]
        kind = AccountKind(kind_raw)
        alias = pieces[2] if len(pieces) == 3 and pieces[2] else f"{kind.value}-{suffix}"
        labels[suffix] = AccountLabel(kind=kind, alias=alias)
    return labels


def _dec(value: Any, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def _dec_or_none(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _parse_time(value: str) -> datetime:
    # Schwab sends e.g. "2026-01-05T15:30:00+0000"
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")


class SchwabReadOnlyBroker:
    """A read-only :class:`broker.base.Broker` backed by schwab-py."""

    def __init__(
        self,
        client: ReadOnlySchwabClient,
        account_labels: Mapping[str, AccountLabel] | None = None,
    ) -> None:
        self.__client = client
        self.__labels = dict(account_labels or {})
        self.__hash_by_alias: dict[str, str] | None = None

    # -- helpers -----------------------------------------------------------

    def __call(self, name: str, request: Callable[[], _Response]) -> Any:
        # Timed and logged (endpoint, latency, HTTP status). The response body is never
        # logged: it holds balances and positions, which the snapshot database stores.
        with runlog.current().timed("schwab_call", endpoint=name) as info:
            response = request()
            info["http_status"] = response.status_code
            if not 200 <= response.status_code < 300:
                raise SchwabError(f"Schwab {name} failed with HTTP {response.status_code}")
            return response.json()

    def __label_for(self, account_number: str) -> AccountLabel:
        suffix = str(account_number)[-LABEL_DIGITS:]
        return self.__labels.get(suffix) or AccountLabel(AccountKind.UNKNOWN, f"account-{suffix}")

    def __hashes(self) -> dict[str, str]:
        if self.__hash_by_alias is None:
            rows = self.__call("get_account_numbers", lambda: self.__client.get_account_numbers())
            self.__hash_by_alias = {
                self.__label_for(row["accountNumber"]).alias: row["hashValue"] for row in rows
            }
        return self.__hash_by_alias

    def __hash_for(self, alias: str) -> str:
        try:
            return self.__hashes()[alias]
        except KeyError:
            raise SchwabError(f"unknown account alias {alias!r}") from None

    # -- Broker interface --------------------------------------------------

    def get_accounts(self) -> list[Account]:
        fields = _positions_field()
        payload = self.__call("get_accounts", lambda: self.__client.get_accounts(fields=fields))
        return [self.__parse_account(item["securitiesAccount"]) for item in payload]

    def __parse_account(self, raw: Mapping[str, Any]) -> Account:
        number = str(raw["accountNumber"])
        label = self.__label_for(number)
        bal = raw.get("currentBalances", {})
        positions = tuple(
            Position(
                symbol=p["instrument"]["symbol"],
                asset_type=p["instrument"].get("assetType", "UNKNOWN"),
                description=p["instrument"].get("description"),
                quantity=_dec(p.get("longQuantity")) - _dec(p.get("shortQuantity")),
                average_price=_dec(p.get("averagePrice")),
                market_value=_dec(p.get("marketValue")),
                day_pnl=_dec(p.get("currentDayProfitLoss")),
            )
            for p in raw.get("positions", [])
        )
        return Account(
            alias=label.alias,
            masked_number=mask_account_number(number),
            kind=label.kind,
            balances=Balances(
                cash=_dec(bal.get("cashBalance")),
                liquidation_value=_dec(bal.get("liquidationValue")),
                money_market=_dec(bal.get("moneyMarketFund")),
            ),
            positions=positions,
        )

    def get_transactions(
        self, account_alias: str, start: datetime, end: datetime
    ) -> list[Transaction]:
        if end <= start:
            raise ValueError("end must be after start")
        if end - start > MAX_TRANSACTION_WINDOW:
            raise ValueError("Schwab allows at most one year of transactions per request")
        account_hash = self.__hash_for(account_alias)
        payload = self.__call(
            "get_transactions",
            lambda: self.__client.get_transactions(account_hash, start_date=start, end_date=end),
        )
        return [self.__parse_transaction(account_alias, t) for t in payload]

    @staticmethod
    def __parse_transaction(alias: str, raw: Mapping[str, Any]) -> Transaction:
        security = next(
            (
                item
                for item in raw.get("transferItems", [])
                if item.get("instrument", {}).get("assetType") not in (None, "CURRENCY")
            ),
            None,
        )
        return Transaction(
            activity_id=str(raw["activityId"]),
            account_alias=alias,
            type=raw.get("type", "UNKNOWN"),
            time=_parse_time(raw["time"]),
            net_amount=_dec(raw.get("netAmount")),
            description=raw.get("description"),
            symbol=security["instrument"].get("symbol") if security else None,
            quantity=_dec_or_none(security.get("amount")) if security else None,
            price=_dec_or_none(security.get("price")) if security else None,
        )

    def get_quotes(self, symbols: Sequence[str]) -> dict[str, Quote]:
        if not symbols:
            return {}
        payload = self.__call("get_quotes", lambda: self.__client.get_quotes(list(symbols)))
        quotes: dict[str, Quote] = {}
        for symbol, body in payload.items():
            q = body.get("quote")
            if not q:  # Schwab returns {"errors": ...} entries for bad symbols
                continue
            # "regular" holds the regular-session (9:30-4:00) figures. "quote" includes
            # after-hours trades, so it keeps moving until 8 PM. Prefer "regular".
            r = body.get("regular") or {}
            at_close = r.get("regularMarketLastPrice") is not None
            quotes[symbol] = Quote(
                symbol=symbol,
                last=_dec(r["regularMarketLastPrice"] if at_close else q.get("lastPrice")),
                close=_dec(q.get("closePrice")),
                net_change=_dec(
                    r.get("regularMarketNetChange", q.get("netChange"))
                    if at_close
                    else q.get("netChange")
                ),
                net_percent_change=_dec(
                    r.get("regularMarketPercentChange", q.get("netPercentChange"))
                    if at_close
                    else q.get("netPercentChange")
                ),
                high_52w=_dec_or_none(q.get("52WeekHigh")),
                low_52w=_dec_or_none(q.get("52WeekLow")),
                at_close=at_close,
            )
        return quotes

    def get_daily_history(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        payload = self.__call(
            "get_price_history",
            lambda: self.__client.get_price_history_every_day(
                symbol, start_datetime=start, end_datetime=end
            ),
        )
        return [
            Candle(
                at=datetime.fromtimestamp(c["datetime"] / 1000, tz=UTC),
                open=_dec(c["open"]),
                high=_dec(c["high"]),
                low=_dec(c["low"]),
                close=_dec(c["close"]),
                volume=int(c.get("volume", 0)),
            )
            for c in payload.get("candles", [])
        ]

    def get_instruments(self, symbols: Sequence[str]) -> list[Instrument]:
        if not symbols:
            return []
        payload = self.__call(
            "get_instruments",
            lambda: self.__client.get_instruments(list(symbols), _symbol_search_projection()),
        )
        return [
            Instrument(
                symbol=i["symbol"],
                asset_type=i.get("assetType", "UNKNOWN"),
                description=i.get("description"),
                cusip=i.get("cusip"),
                exchange=i.get("exchange"),
            )
            for i in payload.get("instruments", [])
        ]

    def get_market_hours(self, day: date) -> MarketHours:
        payload = self.__call(
            "get_market_hours",
            lambda: self.__client.get_market_hours(_equity_market(), date=day),
        )
        session = next(iter(payload.get("equity", {}).values()), None)
        if session is None:
            return MarketHours(market="equity", day=day, is_open=False)
        regular = (session.get("sessionHours") or {}).get("regularMarket") or []
        return MarketHours(
            market="equity",
            day=day,
            is_open=bool(session.get("isOpen")),
            regular_start=datetime.fromisoformat(regular[0]["start"]) if regular else None,
            regular_end=datetime.fromisoformat(regular[-1]["end"]) if regular else None,
        )


# -- schwab-py specifics (imported lazily so tests need no network or token) --


def _import_schwab_quietly() -> None:
    """Import schwab-py without its import-time notices cluttering logs.

    schwab-py announces its 2.0 release and authlib announces an httpx rename
    on import; neither affects us (we pin schwab-py<2.0). Recording the
    warnings swallows them even though authlib forces its own filter.
    """
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        import schwab.auth
        import schwab.client  # noqa: F401


def _positions_field() -> Any:
    from schwab.client import Client

    return [Client.Account.Fields.POSITIONS]


def _symbol_search_projection() -> Any:
    from schwab.client import Client

    return Client.Instrument.Projection.SYMBOL_SEARCH


def _equity_market() -> Any:
    from schwab.client import Client

    return [Client.MarketHours.Market.EQUITY]


def token_age_days(token_path: Path, now: float | None = None) -> float:
    """Days since the refresh token was created (Schwab expires it after 7)."""
    data = json.loads(token_path.read_text())
    created = float(data["creation_timestamp"])
    return ((now if now is not None else time.time()) - created) / 86400


def connect(
    api_key: str,
    app_secret: str,
    token_path: Path,
    callback_url: str,
    account_labels: Mapping[str, AccountLabel] | None = None,
    *,
    interactive: bool = False,
) -> SchwabReadOnlyBroker:
    """Build a broker from a saved token, or run the manual login flow.

    The manual flow prints a Schwab login URL; after approving, the owner
    pastes the redirect URL back. No inbound port is opened.
    """
    _import_schwab_quietly()
    from schwab import auth

    if interactive:
        client = auth.client_from_manual_flow(api_key, app_secret, callback_url, str(token_path))
    else:
        client = auth.client_from_token_file(str(token_path), api_key, app_secret)
    return SchwabReadOnlyBroker(client, account_labels)
