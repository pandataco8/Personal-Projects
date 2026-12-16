"""Summaries of the run log for the ``runs`` command. Pure functions over parsed events."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass
class RunSummary:
    run_id: str
    command: str = "?"
    started: str = ""
    status: str = "running?"  # no run_end yet: still running, or the process was killed
    duration_ms: float | None = None
    llm_cost_usd: Decimal = Decimal(0)
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    errors: list[str] = field(default_factory=list)


def summarize_runs(events: list[dict[str, Any]]) -> list[RunSummary]:
    """One summary per run, newest first."""
    runs: dict[str, RunSummary] = {}
    for e in events:
        run = runs.setdefault(e.get("run_id", ""), RunSummary(run_id=e.get("run_id", "")))
        kind = e.get("kind", "")
        if kind == "run_start":
            run.command = e.get("command", "?")
            run.started = e.get("ts", "")
        elif kind == "run_end":
            run.status = e.get("status", "?")
            run.duration_ms = e.get("duration_ms")
            run.llm_cost_usd = Decimal(str(e.get("llm_cost_usd") or 0))
        else:
            run.counts[kind] += 1
            if e.get("status") == "error":
                run.errors.append(f"{kind}: {e.get('error_type', 'error')}")
    return sorted(runs.values(), key=lambda r: r.started, reverse=True)


def month_llm_spend(events: list[dict[str, Any]], now: datetime) -> tuple[Decimal, int]:
    """(total cost, number of calls) of LLM calls logged in the current calendar month (UTC)."""
    prefix = now.strftime("%Y-%m")
    calls = [
        e
        for e in events
        if e.get("kind") == "llm_call"
        and str(e.get("ts", "")).startswith(prefix)
        and e.get("status") == "ok"
    ]
    return sum((Decimal(str(e.get("cost_usd") or 0)) for e in calls), Decimal(0)), len(calls)
