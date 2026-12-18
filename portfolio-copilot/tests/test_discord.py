from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from config import Settings
from data.market_calendar import EASTERN
from data.snapshot import SkipReason, SnapshotResult
from notify.discord_bot import (
    DISCORD_LIMIT,
    Channel,
    DiscordNotifier,
    DiscordRestTransport,
    split_message,
)
from notify.messages import (
    error_message,
    login_needs_attention,
    login_status,
    online_message,
    snapshot_message,
)
from notify.redact import redact


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[int, list[str]]] = []

    async def send(self, channel_id: int, chunks: list[str]) -> None:
        self.sent.append((channel_id, chunks))


CHANNELS = {Channel.SYSTEM: 111, Channel.ALERTS: 222}

# Made-up credential-shaped strings, assembled at runtime so that secret scanners
# (gitleaks, GitHub push protection) don't mistake the test file for a leak.
FAKE_BOT_TOKEN = ".".join(
    ["MTIzNDU2Nzg5" + "MDEyMzQ1Njc4OQ", "GaBcDe", "abcdefghijklmnop" + "qrstuvwxyz1234"]
)
FAKE_API_KEY = "-".join(["sk", "ant", "api03", "abcdefghijklmnopqrstuvwxyz"])


def send(notifier: DiscordNotifier, channel: Channel, text: str) -> list[str]:
    return asyncio.run(notifier.send(channel, text))


# -- redaction -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "leak"),
    [
        ("account 11112222 is fine", "11112222"),
        ("hash FAKEHASHTAXABLE000000000000000000000000000000000000", "FAKEHASH"),
        (f"key {FAKE_API_KEY}", "abcdefghijklmnop"),
        ("Authorization: Bearer abc.def.ghi", "abc.def.ghi"),
        ("https://127.0.0.1:8182/?code=C0.secretcode%40&session=x", "secretcode"),
        (f"token {FAKE_BOT_TOKEN}", "GaBcDe"),
    ],
)
def test_redact_removes_sensitive_values(text: str, leak: str) -> None:
    assert leak not in redact(text)


def test_redact_masks_account_numbers_to_last_four() -> None:
    assert redact("acct 11112222") == "acct ****2222"


@pytest.mark.parametrize(
    "text",
    [
        "Total $1,234,567.89 across 2 accounts",
        "Snapshot saved for 2026-12-07: 2 accounts, 14 positions.",
        "Login is 6.5 days old, account ****2222",
        "ACME down 12.3% today",
    ],
)
def test_redact_leaves_normal_text_alone(text: str) -> None:
    assert redact(text) == text


# -- splitting -----------------------------------------------------------------


def test_split_keeps_short_messages_whole() -> None:
    assert split_message("hello\nworld") == ["hello\nworld"]


def test_split_long_messages_on_lines_within_limit() -> None:
    text = "\n".join(f"line {i:04d} " + "x" * 80 for i in range(100))
    chunks = split_message(text)
    assert len(chunks) > 1
    assert all(len(c) <= DISCORD_LIMIT for c in chunks)
    assert "\n".join(chunks) == text


def test_split_hard_wraps_a_single_huge_line() -> None:
    chunks = split_message("y" * (DISCORD_LIMIT * 2 + 5))
    assert [len(c) for c in chunks] == [DISCORD_LIMIT, DISCORD_LIMIT, 5]


# -- notifier ------------------------------------------------------------------


def test_notifier_routes_redacts_and_splits() -> None:
    transport = FakeTransport()
    notifier = DiscordNotifier(transport, CHANNELS)
    send(notifier, Channel.ALERTS, "Drop alert for account 33334444")
    assert transport.sent == [(222, ["Drop alert for account ****4444"])]


def test_notifier_refuses_unconfigured_channel() -> None:
    notifier = DiscordNotifier(FakeTransport(), CHANNELS)
    with pytest.raises(RuntimeError, match="weekly_memo"):
        send(notifier, Channel.WEEKLY_MEMO, "memo")


def test_transport_repr_hides_token() -> None:
    assert "secret-bot-token" not in repr(DiscordRestTransport("secret-bot-token"))


# -- message text --------------------------------------------------------------


@pytest.mark.parametrize(
    ("age", "expected"),
    [(1.0, "1.0 days old"), (6.5, "expires in about 12 hours"), (7.2, "has expired")],
)
def test_login_status(age: float, expected: str) -> None:
    assert expected in login_status(age)


def test_login_needs_attention_from_day_six() -> None:
    assert not login_needs_attention(5.9)
    assert login_needs_attention(6.0)


def test_snapshot_message_has_counts_but_no_money() -> None:
    saved = snapshot_message(SnapshotResult(date(2026, 1, 5), 1, accounts=2, positions=3), 2.0)
    assert "2 accounts, 3 positions" in saved
    assert "$" not in saved
    skipped = snapshot_message(
        SnapshotResult(date(2026, 12, 25), None, skipped=SkipReason.MARKET_CLOSED), 2.0
    )
    assert "market closed" in skipped


def test_online_and_error_messages() -> None:
    now = datetime(2026, 1, 5, 17, 0, tzinfo=EASTERN)
    assert "online" in online_message(now, None)
    err = error_message("Daily snapshot", ValueError("acct 11112222 secret detail"))
    assert "ValueError" in err and "secret detail" not in err


# -- settings ------------------------------------------------------------------


def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCHWAB_APP_KEY", "x")
    monkeypatch.setenv("SCHWAB_APP_SECRET", "y")
    monkeypatch.delenv("ORDERS_ENABLED", raising=False)
    for var in (
        "DISCORD_BOT_TOKEN",
        "DISCORD_CHANNEL_ALERTS",
        "DISCORD_CHANNEL_DAILY",
        "DISCORD_CHANNEL_WEEKLY_MEMO",
        "DISCORD_CHANNEL_MONTHLY_PLAN",
        "DISCORD_CHANNEL_SYSTEM",
    ):
        monkeypatch.delenv(var, raising=False)


def test_settings_discord_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "bot-token-should-not-print")
    monkeypatch.setenv("DISCORD_CHANNEL_SYSTEM", "123456789012345678")  # gitleaks:allow
    settings = Settings.from_env(env_file=None)
    token, channels = settings.require_discord()
    assert channels == {"system": 123456789012345678}
    assert "bot-token-should-not-print" not in repr(settings)
    assert token == "bot-token-should-not-print"


def test_settings_discord_missing_or_bad(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    with pytest.raises(RuntimeError, match="DISCORD_BOT_TOKEN"):
        Settings.from_env(env_file=None).require_discord()
    monkeypatch.setenv("DISCORD_CHANNEL_SYSTEM", "#system")
    with pytest.raises(RuntimeError, match="numeric"):
        Settings.from_env(env_file=None)
