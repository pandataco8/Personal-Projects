"""Valuing accounts at the official close, not live after-hours prices. Synthetic data."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import Any

from broker.schwab_readonly import SchwabReadOnlyBroker, parse_account_labels
from data.market_calendar import EASTERN
from data.snapshot import take_snapshot
from data.storage import SnapshotStore
from data.valuation import value_at_close
from fakes import FakeResponse, FakeSchwabClient
from models.portfolio import Account, AccountKind, Balances, Position, Quote

# Shaped like a real Schwab quote after the close: "quote" includes after-hours
# trades, "regular" is the 4:00 PM regular session.
AFTER_HOURS_QUOTE = {
    "BOLT": {
        "assetMainType": "EQUITY",
        "symbol": "BOLT",
        "quote": {
            "lastPrice": 101.0,  # after-hours trade
            "closePrice": 98.0,  # previous session's close
            "netChange": 3.0,
            "netPercentChange": 3.0612,
            "postMarketChange": 1.0,
            "52WeekHigh": 120.0,
            "52WeekLow": 80.0,
        },
        "regular": {
            "regularMarketLastPrice": 100.0,  # the official close
            "regularMarketNetChange": 2.0,
            "regularMarketPercentChange": 2.0408,
            "regularMarketTradeTime": 1797973200257,
        },
    },
    "OLDF": {  # no "regular" section: fall back to the quote fields
        "assetMainType": "MUTUAL_FUND",
        "symbol": "OLDF",
        "quote": {"lastPrice": 10.0, "closePrice": 9.9, "netChange": 0.1, "netPercentChange": 1.0},
    },
}


class QuoteClient(FakeSchwabClient):
    def get_quotes(self, symbols: Any) -> FakeResponse:
        return FakeResponse(AFTER_HOURS_QUOTE)


# -- reading quotes ----------------------------------------------------------------


def test_quotes_use_the_regular_session_close_when_schwab_provides_it() -> None:
    quotes = SchwabReadOnlyBroker(QuoteClient()).get_quotes(["BOLT", "OLDF"])
    bolt = quotes["BOLT"]
    assert bolt.at_close
    assert (bolt.last, bolt.net_change, bolt.net_percent_change) == (
        D("100.0"),
        D("2.0"),
        D("2.0408"),
    )
    assert bolt.close == D("98.0")  # previous session, unchanged
    oldf = quotes["OLDF"]
    assert not oldf.at_close and oldf.last == D("10.0") and oldf.net_percent_change == D("1.0")


# -- valuing accounts ----------------------------------------------------------------


def _quote(symbol: str, last: str, at_close: bool = True) -> Quote:
    return Quote(symbol, D(last), D("98"), D("2"), D("2.04"), at_close=at_close)


def _account(live_price: str) -> Account:
    """100 BOLT held all day (bought below the close), one short put, cash and money market.
    Schwab's live figures use ``live_price`` for BOLT."""
    bolt_live = D(live_price) * 100
    positions = (
        Position("BOLT", "EQUITY", D(100), D(90), bolt_live, day_pnl=(D(live_price) - 98) * 100),
        Position("BOLT  270416P00080000", "OPTION", D(-1), D("3.00"), D(-150), day_pnl=D(20)),
        Position("MMFXX", "MUTUAL_FUND", D(2000), D(1), D(2000), day_pnl=D(0)),
    )
    cash = D(500)
    total = bolt_live - 150 + 2000 + cash
    return Account(
        "Individual", "****2222", AccountKind.TAXABLE,
        Balances(cash=cash, liquidation_value=total), positions,
    )  # fmt: skip


def test_stocks_are_valued_at_the_close_and_totals_follow() -> None:
    quotes = {"BOLT": _quote("BOLT", "100"), "MMFXX": _quote("MMFXX", "1.01")}
    (a,) = value_at_close([_account("101")], quotes)  # live after-hours price 101
    bolt, put, mm = a.positions
    assert bolt.market_value == D(10000) and bolt.day_pnl == D(200)  # 100 x (100 - 98)
    assert put.market_value == D(-150) and put.day_pnl == D(20)  # options untouched
    assert mm.market_value == D(2000)  # money market untouched, even with a quote
    assert a.balances.liquidation_value == D(10000) - 150 + 2000 + 500
    assert a.balances.cash == D(500)


def test_the_close_value_is_the_same_whatever_the_after_hours_price() -> None:
    quotes = {"BOLT": _quote("BOLT", "100")}
    runs = [value_at_close([_account(p)], quotes)[0] for p in ("99.40", "101", "102.75")]
    assert {r.balances.liquidation_value for r in runs} == {D(12350)}
    assert {r.positions[0].day_pnl for r in runs} == {D(200)}


def test_without_a_close_price_nothing_is_changed() -> None:
    account = _account("101")
    assert value_at_close([account], {}) == [account]  # no quote
    assert value_at_close([account], {"BOLT": _quote("BOLT", "100", at_close=False)}) == [account]


# -- the snapshot saves the close --------------------------------------------------------


class AfterHoursClient(FakeSchwabClient):
    """Accounts from the usual fixture, plus a BOLT holding priced live at 101."""

    def get_accounts(self, *, fields: Any = None) -> FakeResponse:
        response = super().get_accounts(fields=fields)
        payload = response.payload
        acct = payload[0]["securitiesAccount"]
        acct["positions"].append(
            {
                "instrument": {"assetType": "EQUITY", "symbol": "BOLT"},
                "longQuantity": 10,
                "shortQuantity": 0,
                "averagePrice": 90.0,
                "marketValue": 1010.0,  # 10 x 101 after hours
                "currentDayProfitLoss": 30.0,  # 10 x (101 - 98)
            }
        )
        acct["currentBalances"]["liquidationValue"] += 1010.0
        return FakeResponse(payload, response.status_code)

    def get_quotes(self, symbols: Any) -> FakeResponse:
        return FakeResponse(AFTER_HOURS_QUOTE)


def test_snapshot_stores_values_at_the_close(tmp_path: Path) -> None:
    labels = parse_account_labels("222:taxable:Individual,444:roth_ira:Roth")
    live = SchwabReadOnlyBroker(AfterHoursClient(), labels)
    live_total = sum(a.balances.liquidation_value for a in live.get_accounts())
    with SnapshotStore(tmp_path / "p.db") as store:
        take_snapshot(live, store, now=datetime(2026, 1, 5, 16, 20, tzinfo=EASTERN))
        snap = store.load(date(2026, 1, 5))
    assert snap is not None
    bolt = next(p for p in snap.accounts[0].positions if p.symbol == "BOLT")
    assert bolt.market_value == D("1000.0") and bolt.day_pnl == D("20.0")  # at 100, not 101
    assert snap.total_value == live_total - 10  # 10 shares x $1 of after-hours move removed
    assert snap.quotes["BOLT"].last == D("100.0")
