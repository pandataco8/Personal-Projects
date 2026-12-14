"""Monthly report for #monthly-plan: Roth room, deposits, next deposit, month review.

Pure Python, no LLM (no API cost). Deposit amounts appear here because the
report goes only to the owner's private Discord server; nothing here is sent
to a model.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

from agents.contributions import ContributionStatus
from data.storage import SnapshotStore
from models.ips import Policy
from signals.portfolio_checks import Severity, analyze

ACCOUNT_NAMES = {
    "roth_ira": "Roth IRA",
    "taxable": "individual (taxable) account",
    "traditional_ira": "traditional IRA",
}


def previous_month(today: date) -> tuple[date, date]:
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


def month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _money(value: Decimal) -> str:
    return f"${value:,.2f}"


def _month_review(store: SnapshotStore, policy: Policy, start: date, end: date) -> list[str]:
    days = [d for d in store.market_dates() if d <= end]
    in_month = [d for d in days if d >= start]
    if not in_month:
        return ["- No snapshots this month."]
    before = [d for d in days if d < start]
    baseline = store.load(before[-1]) if before else None
    snaps = [s for d in in_month if (s := store.load(d)) is not None]
    first = baseline or snaps[0]
    last = snaps[-1]
    lines = []
    if first is not last and first.total_value:
        change = (last.total_value - first.total_value) / first.total_value * 100
        lines.append(f"- Portfolio value: {change:+.1f}% for the month (includes deposits)")
    alerts = 0
    previous = baseline
    for snap in snaps:
        result = analyze(snap, previous, policy, store.peak_total(snap.market_date))
        alerts += len(result.by_severity(Severity.ALERT))
        previous = snap
    lines.append(f"- Alerts raised: {alerts}")
    latest = analyze(last, snaps[-2] if len(snaps) > 1 else baseline, policy)
    window = policy.options.alerts.expiration_reminder_days
    soon = [o for o in latest.short_options if 0 <= o.days_to_expiry <= window]
    lines.append(
        f"- Option expirations in the next {window} days: "
        + (", ".join(f"{o.account_alias} {o.label}" for o in soon) or "none")
    )
    return lines


def compose_monthly_report(
    status: ContributionStatus,
    store: SnapshotStore | None,
    policy: Policy,
    start: date,
    end: date,
) -> str:
    lines = [f"📅 **Monthly report: {start:%B %Y}**", "", "**Roth IRA contributions**"]
    for ry in status.roth_years:
        if ry.limit is None:
            lines.append(f"- {ry.tax_year}: {_money(ry.contributed)} contributed (limit not set)")
        else:
            lines.append(
                f"- {ry.tax_year}: {_money(ry.contributed)} of {_money(ry.limit)} "
                f"contributed, {_money(ry.remaining or Decimal(0))} left "
                f"(deadline {ry.deadline:%b %d, %Y})"
            )

    month = status.deposits_between(start, end)
    lines += ["", f"**Deposits in {start:%B}**"]
    if not month:
        lines.append("- None this month.")
    for d in month:
        year = f" (counts toward {d.tax_year})" if d.tax_year else ""
        lines.append(f"- {d.day:%b %d}: {d.account_alias} {_money(d.amount)}{year}")
    if month:
        by_account: dict[str, Decimal] = {}
        for d in month:
            by_account[d.account_alias] = by_account.get(d.account_alias, Decimal(0)) + d.amount
        split = ", ".join(f"{alias} {_money(v)}" for alias, v in by_account.items())
        lines.append(f"- Total {_money(sum(by_account.values(), Decimal(0)))} ({split})")

    lines += ["", "**Next deposit**"]
    current = next((r for r in status.roth_years if r.tax_year == status.as_of.year), None)
    if status.next_deposit_to == "roth_ira" and current and current.remaining is not None:
        lines.append(
            f"- Roth IRA, per your order (Roth first), until the {_money(current.remaining)} "
            f"left for {current.tax_year} is used."
        )
    elif status.next_deposit_to:
        name = ACCOUNT_NAMES.get(status.next_deposit_to, status.next_deposit_to)
        lines.append(f"- {name.capitalize()}, per your order (the Roth is full for this year).")
    else:
        lines.append("- No contribution order set in your policy.")

    if store is not None:
        lines += ["", "**Month in review**", *_month_review(store, policy, start, end)]
    if status.notes:
        lines += ["", "**Notes**", *[f"- {n}" for n in status.notes]]
    lines += ["", "_Decision support only, not financial or tax advice._"]
    return "\n".join(lines)
