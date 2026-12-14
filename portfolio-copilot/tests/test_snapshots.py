from __future__ import annotations

import sqlite3
import stat
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from broker.schwab_readonly import SchwabReadOnlyBroker, parse_account_labels
from data.market_calendar import EASTERN, is_trading_day, market_close
from data.snapshot import SkipReason, take_snapshot
from data.storage import SnapshotStore
from fakes import FakeSchwabClient

LABELS = parse_account_labels("222:taxable:Individual,444:roth_ira:Roth")
# Monday 2026-01-05 is a regular trading day.
AFTER_CLOSE = datetime(2026, 1, 5, 16, 30, tzinfo=EASTERN)


@pytest.fixture
def broker() -> SchwabReadOnlyBroker:
    return SchwabReadOnlyBroker(FakeSchwabClient(), LABELS)


@pytest.fixture
def store(tmp_path: Path) -> SnapshotStore:
    return SnapshotStore(tmp_path / "private" / "portfolio.db")


# -- market calendar ---------------------------------------------------------


def test_calendar_regular_day_closes_at_four() -> None:
    close = market_close(date(2026, 1, 5))
    assert close is not None
    assert (close.hour, close.minute) == (16, 0)
    assert close.tzinfo is not None


@pytest.mark.parametrize(
    "day",
    [date(2026, 1, 3), date(2026, 12, 25), date(2026, 7, 3)],  # Saturday, Christmas, July 4 obs.
)
def test_calendar_closed_days(day: date) -> None:
    assert not is_trading_day(day)


def test_calendar_early_close_day_after_thanksgiving() -> None:
    close = market_close(date(2026, 11, 27))
    assert close is not None
    assert close.hour == 13


# -- taking snapshots ----------------------------------------------------------


def test_snapshot_after_close_saves_everything(
    broker: SchwabReadOnlyBroker, store: SnapshotStore
) -> None:
    result = take_snapshot(broker, store, now=AFTER_CLOSE)
    assert result.skipped is None
    assert (result.accounts, result.positions) == (2, 3)

    snap = store.load(date(2026, 1, 5))
    assert snap is not None
    assert [a.alias for a in snap.accounts] == ["Individual", "Roth"]
    assert snap.total_value == Decimal("7370.0")
    individual = snap.accounts[0]
    assert individual.masked_number == "****2222"
    assert [p.symbol for p in individual.positions] == ["FAKEETF", "ACME"]
    assert individual.positions[1].average_price == Decimal("150.0")
    assert snap.quotes["ACME"].last == Decimal("130.0")
    assert snap.taken_at == AFTER_CLOSE


def test_snapshot_skips_before_close_and_on_holidays(
    broker: SchwabReadOnlyBroker, store: SnapshotStore
) -> None:
    before = take_snapshot(broker, store, now=datetime(2026, 1, 5, 15, 0, tzinfo=EASTERN))
    assert before.skipped is SkipReason.BEFORE_CLOSE
    holiday = take_snapshot(broker, store, now=datetime(2026, 12, 25, 18, 0, tzinfo=EASTERN))
    assert holiday.skipped is SkipReason.MARKET_CLOSED
    assert store.market_dates() == []


def test_force_ignores_calendar(broker: SchwabReadOnlyBroker, store: SnapshotStore) -> None:
    result = take_snapshot(
        broker, store, now=datetime(2026, 12, 25, 18, 0, tzinfo=EASTERN), force=True
    )
    assert result.skipped is None
    assert store.market_dates() == [date(2026, 12, 25)]


def test_same_day_rerun_replaces(broker: SchwabReadOnlyBroker, store: SnapshotStore) -> None:
    take_snapshot(broker, store, now=AFTER_CLOSE)
    take_snapshot(broker, store, now=AFTER_CLOSE.replace(hour=18))
    assert store.market_dates() == [date(2026, 1, 5)]
    snap = store.load(date(2026, 1, 5))
    assert snap is not None and snap.taken_at.hour == 18
    assert len(snap.accounts) == 2


def test_snapshots_keep_history(broker: SchwabReadOnlyBroker, store: SnapshotStore) -> None:
    take_snapshot(broker, store, now=AFTER_CLOSE)
    take_snapshot(broker, store, now=AFTER_CLOSE.replace(day=6))
    assert store.market_dates() == [date(2026, 1, 5), date(2026, 1, 6)]
    assert store.load(date(2026, 1, 7)) is None


# -- privacy -------------------------------------------------------------------


def test_database_is_owner_only(store: SnapshotStore) -> None:
    mode = stat.S_IMODE(store.path.stat().st_mode)
    assert mode == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700


def test_database_never_holds_full_account_numbers_or_hashes(
    broker: SchwabReadOnlyBroker, store: SnapshotStore
) -> None:
    take_snapshot(broker, store, now=AFTER_CLOSE)
    store.close()
    dump = "\n".join(sqlite3.connect(store.path).iterdump())
    for secret in ("11112222", "33334444", "FAKEHASH"):
        assert secret not in dump
