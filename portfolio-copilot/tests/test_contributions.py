"""Contribution planner and monthly report on synthetic transactions."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from agents.contributions import (
    Adjustment,
    classify_deposits,
    contribution_status,
    load_adjustments,
)
from agents.monthly_report import compose_monthly_report, month_bounds, previous_month
from data.storage import SnapshotStore
from data.transactions import fetch_transactions
from models.portfolio import Transaction
from test_portfolio_checks import POLICY, snap

D = Decimal
KINDS = {"Roth": "roth_ira", "Individual": "taxable"}
LIMITS = POLICY.contributions  # example limits: 2026 -> 7,500


def tx(
    activity: str,
    alias: str,
    day: date,
    amount: str,
    kind: str = "ACH_RECEIPT",
    desc: str | None = None,
) -> Transaction:
    return Transaction(
        activity_id=activity,
        account_alias=alias,
        type=kind,
        time=datetime(day.year, day.month, day.day, 15, tzinfo=UTC),
        net_amount=D(amount),
        description=desc,
    )


HISTORY = [
    tx("1", "Roth", date(2026, 1, 5), "1000"),  # calendar year 2026
    tx("2", "Roth", date(2026, 6, 2), "2000"),
    tx("3", "Individual", date(2026, 6, 16), "1000"),
    tx("4", "Roth", date(2026, 7, 1), "-500", "ACH_DISBURSEMENT"),  # withdrawal: ignored
    tx("5", "Roth", date(2026, 7, 2), "-1200", "TRADE"),  # a buy: ignored
    tx("6", "Roth", date(2027, 2, 3), "1500", desc="ROTH CONTRIBUTION 2026"),
    tx("7", "Roth", date(2027, 3, 3), "500", desc="PRIOR YEAR CONTRIBUTION"),
    tx("8", "Roth", date(2027, 3, 10), "700"),  # calendar year 2027
    tx("9", "Roth", date(2027, 3, 12), "300", "JOURNAL", "TRANSFER FROM BROKERAGE"),
    tx("10", "Individual", date(2027, 3, 20), "1000", "WIRE_IN"),
    # Internal movements: never contributions.
    tx("11", "Roth", date(2026, 6, 3), "2000", "JOURNAL", "BANK SWEEP FR BROKERAGE"),
    tx("12", "Roth", date(2026, 6, 4), "1500", "JOURNAL", "BROKERAGE SWEEP FR BANK"),
    tx("13", "Roth", date(2026, 6, 5), "3000", "JOURNAL", "XYZ CORP NOTE **CALLED** @50 EFF"),
    tx("14", "Roth", date(2026, 6, 6), "12", "CASH_RECEIPT", "INTEREST CREDIT"),
    # A contribution moved from another account at the same broker.
    tx("15", "Roth", date(2025, 12, 22), "5000", "JOURNAL", "IRA REGULAR CONTRIB"),
]


def test_classify_deposits_and_tax_years() -> None:
    deposits = {d.activity_id: d for d in classify_deposits(HISTORY, KINDS)}
    assert set(deposits) == {"1", "2", "3", "6", "7", "8", "9", "10", "15"}  # 11-14 ignored
    assert (deposits["1"].tax_year, deposits["1"].source) == (2026, "calendar year")
    assert (deposits["6"].tax_year, deposits["6"].source) == (2026, "schwab label")
    assert (deposits["7"].tax_year, deposits["7"].source) == (2026, "schwab label")
    assert (deposits["8"].tax_year, deposits["8"].source) == (2027, "calendar year")
    assert deposits["9"].source == "journal (not counted)" and not deposits["9"].counted
    assert (deposits["15"].tax_year, deposits["15"].source) == (2025, "contribution label")
    assert deposits["15"].counted
    assert deposits["3"].tax_year is None  # taxable account: no tax year
    assert deposits["10"].account_kind == "taxable"
    assert (deposits["9"].schwab_type, deposits["9"].description) == (
        "JOURNAL",
        "TRANSFER FROM BROKERAGE",
    )


def test_adjustments_override_and_add() -> None:
    adjustments = [
        Adjustment(date(2027, 3, 10), "Roth", D(700), 2026, activity_id="8"),  # re-designate
        Adjustment(date(2026, 4, 1), "Roth", D(250), 2026, note="contributed at old broker"),
    ]
    deposits = classify_deposits(HISTORY, KINDS, adjustments)
    by_id = {d.activity_id: d for d in deposits if d.activity_id}
    assert (by_id["8"].tax_year, by_id["8"].source) == (2026, "adjustment")
    extra = [d for d in deposits if d.activity_id is None]
    assert len(extra) == 1 and extra[0].amount == D(250) and extra[0].tax_year == 2026


def test_status_early_in_year_shows_both_open_years() -> None:
    deposits = classify_deposits(HISTORY, KINDS)
    status = contribution_status(deposits, LIMITS, as_of=date(2027, 3, 31))
    years = {r.tax_year: r for r in status.roth_years}
    assert set(years) == {2026, 2027}
    assert years[2026].contributed == D(5000)  # 1000 + 2000 + 1500 + 500
    assert years[2026].remaining == D(2500)
    assert years[2026].deadline == date(2027, 4, 15)
    assert years[2027].contributed == D(700)  # the internal journal is not counted
    assert years[2027].limit is None
    assert any("No Roth limit set for 2027" in n for n in status.notes)
    assert any("1 incoming journal(s) were not counted" in n for n in status.notes)


def test_sweeps_never_inflate_contributions() -> None:
    deposits = classify_deposits(HISTORY, KINDS)
    status = contribution_status(deposits, LIMITS, as_of=date(2026, 12, 13))
    (only,) = status.roth_years  # 2025's deadline has passed: not shown
    assert only.tax_year == 2026
    assert only.contributed == D(3000)  # Jan 1,000 + Jun 2,000; sweeps/called/interest ignored
    assert not any(n.startswith("⛔") for n in status.notes)


def test_status_after_deadline_and_next_deposit() -> None:
    deposits = classify_deposits(HISTORY[:3], KINDS)
    status = contribution_status(deposits, LIMITS, as_of=date(2026, 8, 1))
    assert [r.tax_year for r in status.roth_years] == [2026]
    assert status.next_deposit_to == "roth_ira"  # 4,500 of room left
    full = classify_deposits([*HISTORY[:3], tx("x", "Roth", date(2026, 8, 3), "4500")], KINDS)
    status = contribution_status(full, LIMITS, as_of=date(2026, 9, 1))
    assert status.roth_years[0].remaining == D(0)
    assert status.next_deposit_to == "taxable"


def test_excess_contribution_warning() -> None:
    over = classify_deposits([*HISTORY[:3], tx("x", "Roth", date(2026, 8, 3), "5000")], KINDS)
    status = contribution_status(over, LIMITS, as_of=date(2026, 9, 1))
    (warning,) = [n for n in status.notes if n.startswith("⛔")]
    assert "$500.00 over" in warning and "6% a year" in warning and "Apr 15, 2027" in warning


def test_load_adjustments(tmp_path: Path) -> None:
    assert load_adjustments(tmp_path / "missing.yaml") == []
    good = tmp_path / "c.yaml"
    good.write_text(
        "adjustments:\n"
        "  - {date: 2027-02-10, account: Roth, amount: 1000, tax_year: 2026, activity_id: '6'}\n"
    )
    (adj,) = load_adjustments(good)
    assert (adj.tax_year, adj.amount, adj.activity_id) == (2026, D(1000), "6")
    bad = tmp_path / "bad.yaml"
    bad.write_text("adjustments:\n  - {date: 2027-02-10, account: Roth}\n")
    with pytest.raises(ValueError, match="bad contribution adjustment"):
        load_adjustments(bad)


class RangeBroker:
    def __init__(self) -> None:
        self.ranges: list[tuple[str, datetime, datetime]] = []

    def get_transactions(self, alias: str, start: datetime, end: datetime) -> list[Transaction]:
        self.ranges.append((alias, start, end))
        return [t for t in HISTORY if t.account_alias == alias and start <= t.time <= end]


def test_fetch_transactions_chunks_and_dedupes() -> None:
    broker = RangeBroker()
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = datetime(2027, 4, 1, tzinfo=UTC)
    found = fetch_transactions(broker, ["Roth", "Individual"], start, end)  # type: ignore[arg-type]
    assert all(e - s <= timedelta(days=360) for _, s, e in broker.ranges)
    assert len([r for r in broker.ranges if r[0] == "Roth"]) == 2
    expected = sorted((t for t in HISTORY if start <= t.time <= end), key=lambda t: t.time)
    assert [t.activity_id for t in found] == [t.activity_id for t in expected]
    with pytest.raises(ValueError):
        fetch_transactions(broker, ["Roth"], end, start)  # type: ignore[arg-type]


# -- monthly report ------------------------------------------------------------


def test_month_helpers() -> None:
    assert previous_month(date(2027, 3, 1)) == (date(2027, 2, 1), date(2027, 2, 28))
    assert previous_month(date(2027, 1, 1)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert month_bounds(2028, 2) == (date(2028, 2, 1), date(2028, 2, 29))


def test_monthly_report_text() -> None:
    deposits = classify_deposits(HISTORY, KINDS)
    status = contribution_status(deposits, LIMITS, as_of=date(2027, 4, 1))
    report = compose_monthly_report(status, None, POLICY, date(2027, 3, 1), date(2027, 3, 31))
    assert report.startswith("📅 **Monthly report: March 2027**")
    assert (
        "- 2026: $5,000.00 of $7,500.00 contributed, $2,500.00 left (deadline Apr 15, 2027)"
        in report
    )
    assert "- Mar 03: Roth $500.00 (counts toward 2026)" in report
    assert "Mar 12" not in report  # uncounted internal journal is not listed as a deposit
    assert "- Total $2,200.00 (Roth $1,200.00, Individual $1,000.00)" in report
    assert "incoming journal(s) were not counted" in report
    assert "Month in review" not in report  # no snapshot store given
    assert "not financial or tax advice" in report


def test_monthly_report_with_review_and_no_deposits(tmp_path: Path) -> None:
    status = contribution_status([], LIMITS, as_of=date(2026, 9, 1))
    with SnapshotStore(tmp_path / "p.db") as store:
        for day, cash in ((date(2026, 7, 31), "1000"), (date(2026, 8, 31), "1100")):
            s = snap([], cash=cash, day=day)
            store.save(day, s.taken_at, s.accounts, {})
        report = compose_monthly_report(status, store, POLICY, date(2026, 8, 1), date(2026, 8, 31))
    assert "- None this month." in report
    assert "Roth IRA, per your order (Roth first), until the $7,500.00 left for 2026" in report
    assert "- Portfolio value: +10.0% for the month (includes deposits)" in report
    assert "- Alerts raised: 0" in report


def test_uncounted_journal_note_only_for_iras() -> None:
    taxable_journal = tx("20", "Individual", date(2026, 5, 1), "50", "JOURNAL", "MISC CREDIT")
    status = contribution_status(
        classify_deposits([taxable_journal], KINDS), LIMITS, as_of=date(2026, 6, 1)
    )
    assert not any("journal" in n for n in status.notes)
