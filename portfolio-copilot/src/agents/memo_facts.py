"""Deterministic facts for the weekly memo. Pure Python, no LLM.

Only percentages and per-share/contract figures are produced here, never
account balances or account numbers, because this text is sent to the model.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from data.storage import SnapshotStore, StoredSnapshot
from models.ips import Policy
from signals.portfolio_checks import Analysis, Finding, Severity, analyze

WEEK = timedelta(days=7)


@dataclass(frozen=True)
class MemoFacts:
    week_end: date
    snapshots: int
    text: str
    latest: Analysis
    week_alerts: list[Finding]


def _pct_change(new: Decimal, old: Decimal) -> Decimal | None:
    return (new - old) / old * 100 if old else None


def _signed(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{value:+.1f}%"


def strike_distance(price: Decimal | None, strike: Decimal) -> str:
    """How far the stock is from the option's strike, in $ and % of the strike.

    Computed here so the memo model never has to do this arithmetic itself.
    """
    if price is None:
        return "distance to strike unknown"
    gap = price - strike
    if gap == 0:
        return f"exactly at the ${strike:,.2f} strike"
    side = "above" if gap > 0 else "below"
    return (
        f"${abs(gap):,.2f}/share ({abs(gap) / strike * 100:.1f}%) {side} the ${strike:,.2f} strike"
    )


def _dedupe_alerts(alerts: list[Finding]) -> list[tuple[str, int]]:
    """A condition that alerts on several days (e.g. low put coverage) is listed once,
    with its first message and the number of days it alerted."""
    first: dict[str, str] = {}
    days: dict[str, int] = {}
    for f in alerts:
        first.setdefault(f.key, f.message)
        days[f.key] = days.get(f.key, 0) + 1
    return [(first[key], days[key]) for key in first]


def _load_window(
    store: SnapshotStore, week_end: date
) -> tuple[list[StoredSnapshot], StoredSnapshot | None]:
    days = [d for d in store.market_dates() if d <= week_end]
    in_week = [d for d in days if d > week_end - WEEK]
    before = [d for d in days if d <= week_end - WEEK]
    snaps = [s for d in in_week if (s := store.load(d)) is not None]
    baseline = store.load(before[-1]) if before else None
    return snaps, baseline


def build_facts(store: SnapshotStore, policy: Policy, week_end: date) -> MemoFacts | None:
    snaps, baseline = _load_window(store, week_end)
    if not snaps:
        return None
    start = baseline or snaps[0]
    end = snaps[-1]

    # Alerts the daily checks raised during the week (re-derived, so nothing extra is stored).
    week_alerts: list[Finding] = []
    previous = baseline
    for snap in snaps:
        result = analyze(snap, previous, policy, store.peak_total(snap.market_date))
        week_alerts += result.by_severity(Severity.ALERT)
        previous = snap
    latest = analyze(
        end, snaps[-2] if len(snaps) > 1 else baseline, policy, store.peak_total(end.market_date)
    )

    lines = [f"Week ending {end.market_date} ({len(snaps)} daily snapshot(s) this week)", ""]
    lines.append("PORTFOLIO")
    total_change = _pct_change(end.total_value, start.total_value) if start is not end else None
    lines.append(
        f"- Total value change since {start.market_date}: {_signed(total_change)} "
        "(includes any deposits or withdrawals)"
    )
    lines.append(f"- Cash and money market: {latest.cash_pct:.1f}% of total")
    if latest.options_pct:
        lines.append(f"- Short options (owed if closed today): {latest.options_pct:.1f}% of total")

    lines += ["", "HOLDINGS (share of portfolio; price change this week)"]
    for w in latest.weights:
        if w.kind == "money_market":
            continue
        q_new, q_old = end.quotes.get(w.symbol), start.quotes.get(w.symbol)
        move = (
            _pct_change(q_new.last, q_old.last)
            if q_new is not None and q_old is not None and start is not end
            else None
        )
        lev = f", {w.leverage}x leveraged" if w.leverage > 1 else ""
        lines.append(f"- {w.symbol}: {w.pct_of_total:.1f}% ({w.kind}{lev}); week {_signed(move)}")

    lines += ["", "OPTIONS"]
    if not latest.short_options:
        lines.append("- No open option positions.")
    for o in latest.short_options:
        status = "in the money" if o.in_the_money else "out of the money"
        tv = f"time value ${o.time_value:,.2f}/share" if o.time_value is not None else "no quote"
        under = f"underlying ${o.underlying_price:,.2f}" if o.underlying_price is not None else ""
        where = strike_distance(o.underlying_price, o.contract.strike)
        lines.append(
            f"- {o.account_alias}: short {o.contracts} x {o.label}; {status}, {under}, "
            f"{where}, {tv}, {o.days_to_expiry} days to expiration"
        )
    minimum = policy.options.min_put_cash_coverage_pct
    for alias, pct in latest.put_coverage_pct.items():
        ok = "meets" if pct >= minimum else "BELOW"
        lines.append(f"- Put cash coverage, {alias}: {pct:.0f}% ({ok} the {minimum:.0f}% policy)")

    lines += ["", "ALERTS SENT THIS WEEK"]
    lines += [
        f"- {message}" + (f" (on {days} days)" if days > 1 else "")
        for message, days in _dedupe_alerts(week_alerts)
    ] or ["- None."]

    lines += ["", "NOTES FROM THE LATEST CHECK"]
    notes = latest.by_severity(Severity.WATCH) + latest.by_severity(Severity.INFO)
    lines += [f"- {f.message}" for f in notes] or ["- None."]

    window = policy.options.alerts.expiration_reminder_days
    soon = [o for o in latest.short_options if 0 <= o.days_to_expiry <= window]
    lines += ["", f"UPCOMING (next {window} days)"]
    lines += [
        f"- {o.account_alias}: {o.label} expires in {o.days_to_expiry} days" for o in soon
    ] or ["- No option expirations."]

    return MemoFacts(
        week_end=end.market_date,
        snapshots=len(snaps),
        text="\n".join(lines),
        latest=latest,
        week_alerts=week_alerts,
    )
