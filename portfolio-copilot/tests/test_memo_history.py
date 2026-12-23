"""Memo history: posted weekly memos saved in SQLite. Synthetic data only."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import cli
from agents.memo_facts import build_facts
from agents.weekly_memo import SYSTEM_PROMPT_SHA, MemoSummary, compose_memo
from data.market_calendar import EASTERN
from data.storage import SCHEMA_VERSION, SnapshotStore
from notify.discord_bot import Channel, DiscordNotifier
from notify.redact import redact
from observability.runlog import start_run
from test_portfolio_checks import POLICY
from test_weekly_memo import FRI, _save

WEEK = date(2027, 3, 5)
POSTED = datetime(2027, 3, 7, 18, 0, tzinfo=EASTERN)


class FakeTransport:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[int, list[str]]] = []

    async def send(self, channel_id: int, chunks: list[str]) -> None:
        if self.fail:
            raise RuntimeError("Discord is down")
        self.sent.append((channel_id, chunks))


def _store_with_week(path: Path) -> SnapshotStore:
    store = SnapshotStore(path)
    _save(store, date(2027, 2, 26), "100", "0")
    _save(store, FRI, "90", "-10")
    return store


SUMMARY = MemoSummary(
    text="**Bottom line:** No action needed. Ref 123456789012.",  # long digits: redacted
    model="claude-opus-5-5",
    input_tokens=2000,
    output_tokens=500,
)


# -- schema and migration --------------------------------------------------------


def test_new_database_is_created_at_the_current_version(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "p.db") as store:
        assert store.schema_version() == SCHEMA_VERSION == 2
        assert store.memos() == []


def test_version_1_database_upgrades_and_keeps_its_snapshots(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with _store_with_week(path):
        pass
    # Turn it back into a version-1 database: no memos table, version 1.
    with sqlite3.connect(path) as conn:
        conn.execute("DROP INDEX memos_by_week")
        conn.execute("DROP TABLE memos")
        conn.execute("UPDATE schema_version SET version = 1")
    with SnapshotStore(path) as store:
        assert store.schema_version() == 2
        assert store.market_dates() == [date(2027, 2, 26), FRI]  # snapshots kept
        assert store.load(FRI) is not None
        store.save_memo(week_end=WEEK, posted_at=POSTED, memo_text="m", facts_text="f")
        assert len(store.memos()) == 1


def test_unknown_schema_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "future.db"
    with SnapshotStore(path):
        pass
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE schema_version SET version = 99")
    with pytest.raises(RuntimeError, match="unsupported snapshot schema version 99"):
        SnapshotStore(path)


# -- saving and reading ------------------------------------------------------------


def test_memos_are_append_only_and_latest_wins(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "p.db") as store:
        first = store.save_memo(
            week_end=WEEK, posted_at=POSTED, memo_text="first", facts_text="facts",
            cost_usd=D("0.0412"),
        )  # fmt: skip
        second = store.save_memo(
            week_end=WEEK, posted_at=POSTED.replace(hour=19), memo_text="re-post",
            facts_text="facts",
        )  # fmt: skip
        assert [m.id for m in store.memos()] == [second, first]  # newest first
        latest = store.latest_memo(WEEK)
        assert latest is not None and latest.memo_text == "re-post"
        again = store.memo(first)
        assert again is not None and again.memo_text == "first"
        assert again.cost_usd == D("0.0412")  # Decimal round-trips exactly
        assert store.memo(999) is None and store.latest_memo(date(2027, 1, 1)) is None


# -- posting -------------------------------------------------------------------------


def test_posting_saves_exactly_what_discord_received(tmp_path: Path) -> None:
    transport = FakeTransport()
    notifier = DiscordNotifier(transport, {Channel.WEEKLY_MEMO: 444})
    with _store_with_week(tmp_path / "p.db") as store:
        facts = build_facts(store, POLICY, FRI)
        assert facts is not None
        with start_run(tmp_path / "runs.jsonl", "weekly-memo") as run:
            memo_id = cli._post_weekly_memo(notifier, store, facts, SUMMARY, None, now=POSTED)
        m = store.memo(memo_id)
    assert m is not None and transport.sent
    posted = "".join(chunk for _, chunks in transport.sent for chunk in chunks)
    assert m.memo_text == redact(compose_memo(facts, SUMMARY, None))
    assert "123456789012" not in m.memo_text and "****9012" in m.memo_text
    assert "".join(m.memo_text.split()) == "".join(posted.split())  # same text, maybe split
    assert m.facts_text == facts.text and m.summary_text == SUMMARY.text
    assert (m.model, m.prompt_sha, m.input_tokens, m.output_tokens) == (
        "claude-opus-5-5", SYSTEM_PROMPT_SHA, 2000, 500,
    )  # fmt: skip
    assert m.cost_usd == SUMMARY.estimated_cost_usd and m.fallback_reason is None
    assert m.run_id == run.run_id and m.week_end == FRI and m.posted_at == POSTED


def test_facts_only_memo_records_why_the_ai_part_was_missing(tmp_path: Path) -> None:
    notifier = DiscordNotifier(FakeTransport(), {Channel.WEEKLY_MEMO: 444})
    with _store_with_week(tmp_path / "p.db") as store:
        facts = build_facts(store, POLICY, FRI)
        assert facts is not None
        memo_id = cli._post_weekly_memo(notifier, store, facts, None, "rate limited", now=POSTED)
        m = store.memo(memo_id)
    assert m is not None
    assert m.model is None and m.summary_text is None and m.cost_usd is None
    assert m.fallback_reason == "rate limited" and m.run_id is None  # outside a run


def test_a_failed_post_saves_nothing(tmp_path: Path) -> None:
    notifier = DiscordNotifier(FakeTransport(fail=True), {Channel.WEEKLY_MEMO: 444})
    with _store_with_week(tmp_path / "p.db") as store:
        facts = build_facts(store, POLICY, FRI)
        assert facts is not None
        with pytest.raises(RuntimeError, match="Discord is down"):
            cli._post_weekly_memo(notifier, store, facts, SUMMARY, None, now=POSTED)
        assert store.memos() == []


# -- the memos command ------------------------------------------------------------------


def _settings(path: Path) -> Any:
    return SimpleNamespace(snapshot_db_path=path)


def test_memos_command_lists_and_shows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "p.db"
    with SnapshotStore(path) as store:
        ai = store.save_memo(
            week_end=WEEK, posted_at=POSTED, memo_text="AI MEMO", facts_text="f",
            model="claude-opus-5-5", prompt_sha="abc123", input_tokens=2000,
            output_tokens=500, cost_usd=D("0.018"), run_id="run1",
        )  # fmt: skip
        store.save_memo(
            week_end=date(2027, 3, 12), posted_at=POSTED.replace(day=14),
            memo_text="FACTS MEMO", facts_text="f", fallback_reason="rate limited",
        )  # fmt: skip

    assert cli.cmd_memos(_settings(path), show=None, week=None, limit=20) == 0
    listing = capsys.readouterr().out
    assert "claude-opus-5-5" in listing and "$0.018" in listing and "facts only" in listing
    assert listing.index("2027-03-12") < listing.index("2027-03-05")  # newest first

    assert cli.cmd_memos(_settings(path), show=ai, week=None, limit=20) == 0
    shown = capsys.readouterr().out
    assert "AI MEMO" in shown and "prompt abc123" in shown and "run run1" in shown

    assert cli.cmd_memos(_settings(path), show=None, week="2027-03-12", limit=20) == 0
    assert "facts only (rate limited)" in capsys.readouterr().out

    assert cli.cmd_memos(_settings(path), show=999, week=None, limit=20) == 1


def test_memos_command_without_a_database(tmp_path: Path) -> None:
    assert cli.cmd_memos(_settings(tmp_path / "none.db"), show=None, week=None, limit=5) == 1
