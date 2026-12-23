"""Take a daily snapshot: accounts, positions and quotes for everything held."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from broker.base import Broker
from data.market_calendar import EASTERN, market_close, today_eastern
from data.storage import SnapshotStore
from data.valuation import value_at_close
from signals.instruments import parse_option_symbol


class SkipReason(StrEnum):
    MARKET_CLOSED = "market closed today"
    BEFORE_CLOSE = "market has not closed yet"


@dataclass(frozen=True)
class SnapshotResult:
    market_date: date
    snapshot_id: int | None
    accounts: int = 0
    positions: int = 0
    skipped: SkipReason | None = None


def take_snapshot(
    broker: Broker,
    store: SnapshotStore,
    *,
    now: datetime | None = None,
    force: bool = False,
) -> SnapshotResult:
    """Snapshot after the close on trading days. ``force`` skips the calendar checks."""
    now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    day = today_eastern(now)
    if not force:
        close = market_close(day)
        if close is None:
            return SnapshotResult(day, None, skipped=SkipReason.MARKET_CLOSED)
        if now < close:
            return SnapshotResult(day, None, skipped=SkipReason.BEFORE_CLOSE)

    accounts = broker.get_accounts()
    symbols = {p.symbol for a in accounts for p in a.positions}
    # Quote each option's underlying too (needed for moneyness), even if not held.
    symbols |= {
        c.underlying
        for a in accounts
        for p in a.positions
        if p.asset_type == "OPTION" and (c := parse_option_symbol(p.symbol)) is not None
    }
    quotes = broker.get_quotes(sorted(symbols))
    # Describe the close, not whatever after-hours prices are at the moment we run.
    accounts = value_at_close(accounts, quotes)
    snapshot_id = store.save(day, now, accounts, quotes)
    return SnapshotResult(
        market_date=day,
        snapshot_id=snapshot_id,
        accounts=len(accounts),
        positions=sum(len(a.positions) for a in accounts),
    )
