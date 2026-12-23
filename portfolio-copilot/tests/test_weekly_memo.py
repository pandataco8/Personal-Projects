"""Weekly memo on synthetic snapshots with a fake Claude client (no API calls)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from agents.memo_facts import build_facts, strike_distance
from agents.weekly_memo import (
    DEFAULT_MODEL,
    MemoSummary,
    MemoUnavailable,
    compose_memo,
    summarize,
)
from data.market_calendar import EASTERN
from data.storage import SnapshotStore
from test_portfolio_checks import POLICY, PUT, pos, quote, snap

D = Decimal
FRI = date(2027, 3, 5)  # week ending Friday


def _save(store: SnapshotStore, day: date, last: str, pct: str, cash: str = "6000") -> None:
    s = snap(
        [pos("AAA", "10", str(D(last) * 10)), pos(PUT, "-1", "-200", "OPTION")],
        cash=cash,
        day=day,
        quotes=[quote("AAA", last, pct, high="120"), quote("FAKE", "55")],
    )
    store.save(
        day, datetime(day.year, day.month, day.day, 16, 30, tzinfo=EASTERN), s.accounts, s.quotes
    )


@pytest.fixture
def store(tmp_path: Path) -> SnapshotStore:
    st = SnapshotStore(tmp_path / "p.db")
    _save(st, date(2027, 2, 26), "100", "0")  # baseline (previous Friday)
    _save(st, date(2027, 3, 1), "99", "-1")
    _save(st, date(2027, 3, 3), "82", "-17")  # big one-day drop mid-week
    _save(st, FRI, "90", "+9.8")
    return st


class FakeMessages:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


def reply(text: str = "**Bottom line:** No action needed.", stop: str = "end_turn") -> Any:
    return SimpleNamespace(
        stop_reason=stop,
        model=DEFAULT_MODEL,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(input_tokens=2000, output_tokens=500),
    )


# -- facts ---------------------------------------------------------------------


def test_facts_cover_the_week(store: SnapshotStore) -> None:
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    assert facts.week_end == FRI and facts.snapshots == 3
    text = facts.text
    assert "Week ending 2027-03-05 (3 daily snapshot(s) this week)" in text
    assert "since 2027-02-26" in text
    assert "AAA:" in text and "week -10.0%" in text  # 100 -> 90 vs the baseline
    assert "short 1 x FAKE 16 Apr 2027 $50.00 PUT" in text
    assert "Put cash coverage, Roth: 120%" in text
    # the mid-week drop alert is re-derived for the memo
    assert any("AAA fell 17.0% today" in f.message for f in facts.week_alerts)
    assert "AAA fell 17.0% today" in text


def test_facts_never_include_balances_or_account_numbers(store: SnapshotStore) -> None:
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    for leak in ("****1111", "6,000", "6000", "6,900", "liquidation"):
        assert leak not in facts.text


def test_no_snapshots_means_no_memo(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "empty.db") as empty:
        assert build_facts(empty, POLICY, FRI) is None


# -- Claude call ------------------------------------------------------------------


def test_summarize_sends_policy_and_facts(store: SnapshotStore) -> None:
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    api = FakeMessages(reply())
    summary = summarize(facts, api)
    assert summary.text == "**Bottom line:** No action needed."
    assert summary.estimated_cost_usd == D("0.018")  # 2,000 x $4/M + 500 x $20/M
    kw = api.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["output_config"] == {"effort": "medium"}
    assert "never as a reason to sell" in kw["system"]
    assert "Use only the facts provided" in kw["system"]
    assert facts.text in kw["messages"][0]["content"]
    assert "thinking" not in kw  # thinking can't be disabled on this model; effort controls it


def test_model_can_be_overridden(store: SnapshotStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMO_MODEL", "claude-sonnet-5-5")
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    api = FakeMessages(reply())
    summarize(facts, api)
    assert api.kwargs["model"] == "claude-sonnet-5-5"


def _status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("error", response=httpx2.Response(code, request=request), body=None)


@pytest.mark.parametrize(
    ("api", "reason"),
    [
        (FakeMessages(reply(stop="refusal")), "declined"),
        (FakeMessages(reply(text="  ")), "no text"),
        (FakeMessages(error=_status_error(anthropic.AuthenticationError, 401)), "API key"),
        (FakeMessages(error=_status_error(anthropic.PermissionDeniedError, 403)), "credit"),
        (FakeMessages(error=_status_error(anthropic.RateLimitError, 429)), "rate limited"),
        (FakeMessages(error=_status_error(anthropic.InternalServerError, 500)), "API error 500"),
        (
            FakeMessages(
                error=anthropic.APIConnectionError(
                    request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
                )
            ),
            "could not reach",
        ),
    ],
)
def test_failures_become_memo_unavailable(
    store: SnapshotStore, api: FakeMessages, reason: str
) -> None:
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    with pytest.raises(MemoUnavailable, match=reason):
        summarize(facts, api)


# -- final message --------------------------------------------------------------------


def test_compose_with_and_without_summary(store: SnapshotStore) -> None:
    facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    summary = MemoSummary("**Bottom line:** Hold steady.", DEFAULT_MODEL, 1, 1)
    memo = compose_memo(facts, summary)
    assert memo.startswith("🗓️ **Weekly memo, week ending 2027-03-05**")
    assert "Hold steady." in memo and "**Details**" in memo and facts.text in memo
    assert "not financial advice" in memo
    assert "```" not in memo
    fallback = compose_memo(facts, None, "API key rejected or expired")
    assert "AI summary unavailable (API key rejected or expired)" in fallback
    assert facts.text in fallback


def test_single_snapshot_week_shows_no_fake_changes(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "one.db") as one:
        _save(one, FRI, "90", "-1")
        facts = build_facts(one, POLICY, FRI)
    assert facts is not None
    assert "week n/a" in facts.text and "+0.0%" not in facts.text


def test_repeated_alerts_are_listed_once_with_a_day_count(tmp_path: Path) -> None:
    """Low put coverage alerts every day it persists; the memo lists it once."""
    with SnapshotStore(tmp_path / "cov.db") as cov:
        for day in (date(2027, 3, 1), date(2027, 3, 2), date(2027, 3, 3)):
            s = snap([pos(PUT, "-2", "-600", "OPTION")], cash="9000", day=day,
                     quotes=[quote("FAKE", "55")])  # fmt: skip
            cov.save(day, s.taken_at, s.accounts, s.quotes)
        facts = build_facts(cov, POLICY, date(2027, 3, 3))
    assert facts is not None
    assert len(facts.week_alerts) == 3  # the raw alerts are kept for analysis
    section = facts.text.split("ALERTS SENT THIS WEEK")[1].split("NOTES")[0]
    assert section.count("cover 90%") == 1 and "(on 3 days)" in section


def test_strike_distance_is_computed_in_code_not_by_the_model() -> None:
    assert strike_distance(D("101"), D("90")) == "$11.00/share (12.2%) above the $90.00 strike"
    assert strike_distance(D("101"), D("110")) == "$9.00/share (8.2%) below the $110.00 strike"
    assert strike_distance(D("50"), D("50")) == "exactly at the $50.00 strike"
    assert strike_distance(None, D("50")) == "distance to strike unknown"


def test_option_lines_include_the_distance_to_strike(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "opt.db") as db:
        s = snap([pos(PUT, "-1", "-300", "OPTION")], cash="9000", day=FRI,
                 quotes=[quote("FAKE", "55")])  # fmt: skip
        db.save(FRI, s.taken_at, s.accounts, s.quotes)
        facts = build_facts(db, POLICY, FRI)
    assert facts is not None
    options = facts.text.split("OPTIONS")[1].split("ALERTS")[0]
    assert "$5.00/share (10.0%) above the $50.00 strike" in options


def test_prompt_keeps_the_rules_the_eval_found_were_needed() -> None:
    """Rules added after the baseline eval (see evals/weekly_memo/RESULTS.md)."""
    from agents.weekly_memo import SYSTEM_PROMPT

    assert "Never calculate new numbers" in SYSTEM_PROMPT
    assert "the bottom line names it" in SYSTEM_PROMPT
    assert "Don't suggest optional trades" in SYSTEM_PROMPT
