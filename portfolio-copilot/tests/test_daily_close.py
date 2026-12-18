"""The daily close summary posted to #daily. Synthetic accounts only."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

import cli
from data.storage import SnapshotStore, StoredSnapshot
from models.portfolio import Account, AccountKind, Balances, Position
from notify.discord_bot import Channel, DiscordNotifier
from notify.messages import alerts_message, daily_close_message, day_change
from signals.portfolio_checks import Finding, Severity

DAY = date(2026, 3, 4)  # a Wednesday


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[int, list[str]]] = []

    async def send(self, channel_id: int, chunks: list[str]) -> None:
        self.sent.append((channel_id, chunks))


def _account(alias: str, last4: str, value: str, pnl: list[str]) -> Account:
    positions = tuple(
        Position(
            symbol=f"SYM{i}",
            asset_type="EQUITY",
            quantity=D(10),
            average_price=D(50),
            market_value=D(600),
            day_pnl=D(p),
        )
        for i, p in enumerate(pnl)
    )
    return Account(
        alias=alias,
        masked_number=f"****{last4}",
        kind=AccountKind.TAXABLE,
        balances=Balances(cash=D(100), liquidation_value=D(value)),
        positions=positions,
    )


def _snapshot(*accounts: Account, day: date = DAY) -> StoredSnapshot:
    return StoredSnapshot(
        market_date=day,
        taken_at=datetime(day.year, day.month, day.day, 21, 20, tzinfo=UTC),
        accounts=accounts,
        quotes={},
    )


UP = _snapshot(
    _account("individual", "1111", "12345.67", ["100.50", "-20.25"]),
    _account("roth", "2222", "8000", ["19.75"]),
)
ALERT = Finding(
    check="daily_drop",
    severity=Severity.ALERT,
    message="SYM0 fell 16% today. Per your policy this is context, not a sell signal.",
    key="holding:SYM0",
)


# -- message text --------------------------------------------------------------


def test_day_change_sums_schwab_position_pnl() -> None:
    assert day_change(UP) == D("100.00")


def test_daily_message_shows_total_accounts_and_change() -> None:
    text = daily_close_message(UP, [])
    assert "📈 **Market closed · Wed Mar 04, 2026**" in text
    # Total 20,345.67 with +100 today, so the day started at 20,245.67: +0.49%.
    assert "Total: **$20,345.67** (+$100.00, +0.49% today)" in text
    assert "• individual ****1111: $12,345.67 (+$80.25)" in text
    assert "• roth ****2222: $8,000.00 (+$19.75)" in text
    assert "No rules triggered" in text
    assert "URGENT" not in text


def test_daily_message_on_a_down_day() -> None:
    down = _snapshot(_account("roth", "2222", "9000", ["-250"]))
    text = daily_close_message(down, [])
    assert text.startswith("📉")
    assert "(-$250.00, -2.70% today)" in text


def test_daily_message_flags_triggered_rules_as_urgent() -> None:
    text = daily_close_message(UP, [ALERT])
    assert "🚨 **URGENT: 1 rule triggered** (details in #alerts)" in text
    assert ALERT.message in text
    assert "No rules triggered" not in text


def test_alerts_message_is_marked_urgent() -> None:
    assert alerts_message(DAY, [ALERT, ALERT]).startswith("🚨 **URGENT: 2 rules triggered**")


def test_daily_message_survives_redaction_and_shows_no_full_numbers() -> None:
    notifier = DiscordNotifier(FakeTransport(), {Channel.DAILY: 333})
    (chunk,) = asyncio.run(notifier.send(Channel.DAILY, daily_close_message(UP, [])))
    assert "$12,345.67" in chunk and "****1111" in chunk  # amounts are not mangled


def test_empty_portfolio_has_no_percent() -> None:
    text = daily_close_message(_snapshot(_account("roth", "2222", "0", [])), [])
    assert "Total: **$0.00** (+$0.00 today)" in text


# -- posting -------------------------------------------------------------------


def test_daily_close_posts_once_per_day(tmp_path: Path) -> None:
    transport = FakeTransport()
    notifier = DiscordNotifier(transport, {Channel.DAILY: 333})
    with SnapshotStore(tmp_path / "p.db") as store:
        assert cli._post_daily_close(notifier, store, UP, [], today=DAY)
        assert not cli._post_daily_close(notifier, store, UP, [], today=DAY)
    assert [cid for cid, _ in transport.sent] == [333]


def test_daily_close_skips_an_old_snapshot(tmp_path: Path) -> None:
    transport = FakeTransport()
    notifier = DiscordNotifier(transport, {Channel.DAILY: 333})
    with SnapshotStore(tmp_path / "p.db") as store:
        assert not cli._post_daily_close(notifier, store, UP, [], today=date(2026, 3, 5))
    assert transport.sent == []


def test_daily_close_without_channel_is_skipped_not_fatal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notifier = DiscordNotifier(FakeTransport(), {Channel.ALERTS: 222})
    with SnapshotStore(tmp_path / "p.db") as store:
        assert not cli._post_daily_close(notifier, store, UP, [], today=DAY)
        # Not recorded, so it posts once the channel is configured.
        assert not store.alert_sent(DAY, cli.DAILY_CLOSE_KEY)
    assert "DISCORD_CHANNEL_DAILY" in capsys.readouterr().out
