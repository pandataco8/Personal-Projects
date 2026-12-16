"""Run log: JSON Lines events, latency/status, retention, and what must never be logged."""

from __future__ import annotations

import json
import stat
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from agents.memo_facts import build_facts
from agents.weekly_memo import summarize
from broker.schwab_readonly import SchwabError, SchwabReadOnlyBroker, parse_account_labels
from data.storage import SnapshotStore
from fakes import FakeSchwabClient
from notify.discord_bot import Channel, DiscordNotifier
from observability import runlog
from observability.summary import month_llm_spend, summarize_runs
from test_portfolio_checks import POLICY
from test_weekly_memo import FRI, FakeMessages, _save, reply

LABELS = parse_account_labels("222:taxable:Individual,444:roth_ira:Roth")


@pytest.fixture
def log_path(tmp_path: Path) -> Path:
    return tmp_path / "private" / "logs" / "runs.jsonl"


def events(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


# -- the logger itself -------------------------------------------------------------


def test_run_writes_start_and_end_with_one_run_id(log_path: Path) -> None:
    with runlog.start_run(log_path, "snapshot", force=True) as run:
        run.event("note", detail="hello")
        run.exit_code = 0
    found = events(log_path)
    assert [e["kind"] for e in found] == ["run_start", "note", "run_end"]
    assert len({e["run_id"] for e in found}) == 1 and found[0]["run_id"] == run.run_id
    assert found[0]["command"] == "snapshot" and found[0]["force"] is True
    end = found[-1]
    assert end["status"] == "ok" and end["exit_code"] == 0
    assert isinstance(end["duration_ms"], float)
    assert datetime.fromisoformat(str(found[0]["ts"])).tzinfo is not None


def test_log_file_and_folder_are_owner_only(log_path: Path) -> None:
    with runlog.start_run(log_path, "analyze"):
        pass
    assert stat.S_IMODE(log_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(log_path.parent.stat().st_mode) == 0o700


def test_nonzero_exit_and_exceptions_mark_the_run(log_path: Path) -> None:
    with runlog.start_run(log_path, "snapshot") as run:
        run.exit_code = 1
    with pytest.raises(ValueError), runlog.start_run(log_path, "analyze"):
        raise ValueError("boom")
    ends = [e for e in events(log_path) if e["kind"] == "run_end"]
    assert [(e["status"], e["error_type"]) for e in ends] == [
        ("failed", None),
        ("error", "ValueError"),
    ]


def test_timed_records_latency_and_errors_with_redaction(log_path: Path) -> None:
    with runlog.start_run(log_path, "x") as run:
        with run.timed("schwab_call", endpoint="get_quotes") as info:
            info["http_status"] = 200
        with pytest.raises(RuntimeError), run.timed("discord_post", channel="system"):
            raise RuntimeError(
                "failed for account 11112222 with token sk-ant-abcdefghijklmnopqrstu"
            )
    ok, bad = [e for e in events(log_path) if e["kind"] in ("schwab_call", "discord_post")]
    assert ok["status"] == "ok" and ok["http_status"] == 200 and isinstance(ok["latency_ms"], float)
    assert bad["status"] == "error" and bad["error_type"] == "RuntimeError"
    assert "11112222" not in str(bad["error"]) and "sk-ant" not in str(bad["error"])


def test_outside_a_run_nothing_is_written(tmp_path: Path) -> None:
    runlog.current().event("ignored", x=1)
    with runlog.current().timed("ignored"):
        pass
    assert list(tmp_path.iterdir()) == []


def test_old_lines_are_pruned(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True)
    now = datetime(2027, 6, 1, tzinfo=UTC)
    old = {"ts": (now - timedelta(days=91)).isoformat(), "run_id": "old", "kind": "x"}
    recent = {"ts": (now - timedelta(days=89)).isoformat(), "run_id": "new", "kind": "x"}
    log_path.write_text(f"{json.dumps(old)}\n{json.dumps(recent)}\nnot json\n")
    assert runlog.prune(log_path, now=now) == 2  # the old line and the unreadable one
    assert [e["run_id"] for e in events(log_path)] == ["new"]


# -- instrumented calls ------------------------------------------------------------------


def test_schwab_calls_log_endpoint_and_status_but_never_data(log_path: Path) -> None:
    broker = SchwabReadOnlyBroker(FakeSchwabClient(), LABELS)
    with runlog.start_run(log_path, "holdings"):
        broker.get_accounts()
        broker.get_quotes(["ACME"])
    calls = [e for e in events(log_path) if e["kind"] == "schwab_call"]
    assert [(e["endpoint"], e["http_status"], e["status"]) for e in calls] == [
        ("get_accounts", 200, "ok"),
        ("get_quotes", 200, "ok"),
    ]
    text = log_path.read_text()
    for leak in ("11112222", "33334444", "FAKEHASH", "5270", "4500", "ACME SYNTHETIC"):
        assert leak not in text


def test_failed_schwab_call_is_logged_as_error(log_path: Path) -> None:
    broker = SchwabReadOnlyBroker(FakeSchwabClient(status_code=401), LABELS)
    with runlog.start_run(log_path, "holdings"), pytest.raises(SchwabError):
        broker.get_accounts()
    (call,) = [e for e in events(log_path) if e["kind"] == "schwab_call"]
    assert (call["status"], call["http_status"], call["error_type"]) == (
        "error",
        401,
        "SchwabError",
    )


def test_llm_call_logs_tokens_cost_and_full_memo_text(log_path: Path, tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "p.db") as store:
        _save(store, FRI, "90", "-1")
        facts = build_facts(store, POLICY, FRI)
    assert facts is not None
    with runlog.start_run(log_path, "weekly-memo"):
        summarize(facts, FakeMessages(reply("**Bottom line:** No action needed.")))
    found = events(log_path)
    (call,) = [e for e in found if e["kind"] == "llm_call"]
    assert call["purpose"] == "weekly_memo" and call["model"] == "claude-opus-5-5"
    assert (call["input_tokens"], call["output_tokens"]) == (2000, 500)
    assert call["cost_usd"] == pytest.approx(0.018)
    assert call["stop_reason"] == "end_turn" and call["status"] == "ok"
    assert facts.text in str(call["input_text"])
    assert call["output_text"] == "**Bottom line:** No action needed."
    assert len(str(call["system_prompt_sha"])) == 12
    assert found[-1]["llm_cost_usd"] == pytest.approx(0.018)  # rolled up on run_end


def test_discord_posts_log_channel_and_size_not_text(log_path: Path) -> None:
    class Transport:
        async def send(self, channel_id: int, chunks: list[str]) -> None:
            return None

    import asyncio

    notifier = DiscordNotifier(Transport(), {Channel.ALERTS: 1})
    with runlog.start_run(log_path, "analyze"):
        asyncio.run(notifier.send(Channel.ALERTS, "secret holding detail"))
    (post,) = [e for e in events(log_path) if e["kind"] == "discord_post"]
    assert (post["channel"], post["parts"], post["status"]) == ("alerts", 1, "ok")
    assert "secret holding detail" not in log_path.read_text()


# -- summaries -------------------------------------------------------------------------


def test_summaries_and_month_spend() -> None:
    evs = [
        {
            "ts": "2027-03-01T21:00:00+00:00",
            "run_id": "a",
            "kind": "run_start",
            "command": "snapshot",
        },
        {"ts": "2027-03-01T21:00:01+00:00", "run_id": "a", "kind": "schwab_call", "status": "ok"},
        {
            "ts": "2027-03-01T21:00:02+00:00",
            "run_id": "a",
            "kind": "schwab_call",
            "status": "error",
            "error_type": "SchwabError",
        },
        {
            "ts": "2027-03-01T21:00:03+00:00",
            "run_id": "a",
            "kind": "run_end",
            "status": "error",
            "duration_ms": 3000.0,
            "llm_cost_usd": 0,
        },
        {
            "ts": "2027-03-07T23:00:00+00:00",
            "run_id": "b",
            "kind": "run_start",
            "command": "weekly-memo",
        },
        {
            "ts": "2027-03-07T23:00:09+00:00",
            "run_id": "b",
            "kind": "llm_call",
            "status": "ok",
            "cost_usd": 0.037,
        },
        {
            "ts": "2027-02-28T23:00:09+00:00",
            "run_id": "c",
            "kind": "llm_call",
            "status": "ok",
            "cost_usd": 0.05,
        },  # last month: not counted
    ]
    runs = summarize_runs(evs)
    assert [r.run_id for r in runs[:2]] == ["b", "a"]
    a = next(r for r in runs if r.run_id == "a")
    assert (
        a.status == "error"
        and a.counts["schwab_call"] == 2
        and a.errors == ["schwab_call: SchwabError"]
    )
    assert next(r for r in runs if r.run_id == "b").status == "running?"  # no run_end logged
    spend, calls = month_llm_spend(evs, datetime(2027, 3, 15, tzinfo=UTC))
    assert (spend, calls) == (Decimal("0.037"), 1)
