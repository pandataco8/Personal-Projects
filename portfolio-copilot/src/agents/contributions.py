"""Contribution planner: Roth room per tax year and where deposits went. Pure Python.

Brokerage history mixes real deposits with internal cash movements, so a
transaction counts as a deposit only when it is:

- money from outside the broker (ACH, wire, cash receipt, electronic funding), or
- labelled as a contribution by the broker (e.g. a journal "IRA REGULAR CONTRIB"
  when the money comes from another account at the same broker).

Never counted: sweeps between the account and its bank/money-market sweep,
called or redeemed securities, interest and dividends. Other internal journals
are not counted but are listed for checking, in case one was a contribution.

For a Roth IRA each counted deposit belongs to a tax year:

1. a manual adjustment in ``private/contributions.yaml`` wins;
2. otherwise a year named in the broker's contribution label
   (e.g. "ROTH CONTRIBUTION 2026", or "PRIOR YEAR" = the year before);
3. otherwise the calendar year of the deposit.

Contributions for a tax year are allowed until April 15 of the next year, so
deposits from January to mid-April may belong to the previous year: check the
first months of each year and add an adjustment if the broker doesn't label them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from models.ips import ContributionsPolicy
from models.portfolio import Transaction

EXTERNAL_TYPES = frozenset({"ACH_RECEIPT", "CASH_RECEIPT", "WIRE_IN", "ELECTRONIC_FUND"})
DEPOSIT_TYPES = EXTERNAL_TYPES | {"JOURNAL"}
# Internal movements and security proceeds, never contributions.
INTERNAL_MARKERS = (
    "SWEEP",
    "CALLED",
    "REDEMPTION",
    "REDEEMED",
    "MATURITY",
    "INTEREST",
    "DIVIDEND",
    "REINVEST",
)
UNCOUNTED_JOURNAL = "journal (not counted)"
_YEAR = re.compile(r"\b(20\d{2})\b")
ZERO = Decimal(0)


@dataclass(frozen=True)
class Deposit:
    day: date
    account_alias: str
    account_kind: str
    amount: Decimal
    tax_year: int | None  # Roth/IRA only
    source: str  # "adjustment", "schwab label", "contribution label", "calendar year",
    # "deposit" (taxable), or UNCOUNTED_JOURNAL
    activity_id: str | None = None
    schwab_type: str | None = None
    description: str | None = None

    @property
    def counted(self) -> bool:
        return self.source != UNCOUNTED_JOURNAL


@dataclass(frozen=True)
class Adjustment:
    day: date
    account_alias: str
    amount: Decimal
    tax_year: int
    note: str = ""
    activity_id: str | None = None  # if set, replaces that Schwab deposit's tax year


@dataclass(frozen=True)
class RothYear:
    tax_year: int
    contributed: Decimal
    limit: Decimal | None

    @property
    def remaining(self) -> Decimal | None:
        return None if self.limit is None else max(self.limit - self.contributed, ZERO)

    @property
    def excess(self) -> Decimal:
        return max(self.contributed - self.limit, ZERO) if self.limit is not None else ZERO

    @property
    def deadline(self) -> date:
        return date(self.tax_year + 1, 4, 15)


@dataclass
class ContributionStatus:
    as_of: date
    deposits: list[Deposit] = field(default_factory=list)
    roth_years: list[RothYear] = field(default_factory=list)
    next_deposit_to: str | None = None
    notes: list[str] = field(default_factory=list)

    def deposits_between(self, start: date, end: date) -> list[Deposit]:
        """Counted deposits in a date range."""
        return [d for d in self.deposits if d.counted and start <= d.day <= end]


def load_adjustments(path: Path | str) -> list[Adjustment]:
    """Optional manual corrections; a missing file means none."""
    path = Path(path)
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text()) or {}
    items: list[Mapping[str, Any]] = raw.get("adjustments") or []
    adjustments = []
    for item in items:
        try:
            adjustments.append(
                Adjustment(
                    day=date.fromisoformat(str(item["date"])),
                    account_alias=str(item["account"]),
                    amount=Decimal(str(item["amount"])),
                    tax_year=int(item["tax_year"]),
                    note=str(item.get("note", "")),
                    activity_id=str(item["activity_id"]) if item.get("activity_id") else None,
                )
            )
        except (KeyError, ValueError, ArithmeticError) as exc:
            raise ValueError(f"bad contribution adjustment {dict(item)}: {exc}") from exc
    return adjustments


def _labelled_year(description: str | None, day: date) -> int | None:
    text = (description or "").upper()
    if "CONTRIB" not in text:
        return None
    if "PRIOR YEAR" in text or "PRIOR YR" in text:
        return day.year - 1
    match = _YEAR.search(text)
    return int(match.group(1)) if match else None


def _kind_of_inflow(t: Transaction) -> str | None:
    """'contribution', 'external', 'journal' (uncounted, for checking) or None (ignore)."""
    if t.type not in DEPOSIT_TYPES or t.net_amount <= 0:
        return None
    text = (t.description or "").upper()
    if "CONTRIB" in text:
        return "contribution"
    if any(marker in text for marker in INTERNAL_MARKERS):
        return None
    return "external" if t.type in EXTERNAL_TYPES else "journal"


def classify_deposits(
    transactions: Iterable[Transaction],
    account_kinds: Mapping[str, str],
    adjustments: Sequence[Adjustment] = (),
) -> list[Deposit]:
    overrides = {a.activity_id: a for a in adjustments if a.activity_id}
    deposits: list[Deposit] = []
    for t in transactions:
        inflow = _kind_of_inflow(t)
        override = overrides.get(t.activity_id)
        if inflow is None and override is None:
            continue
        kind = account_kinds.get(t.account_alias, "unknown")
        day = t.time.date()
        tax_year: int | None = None
        source = "deposit"
        if override is not None:
            tax_year, source = override.tax_year, "adjustment"
        elif inflow == "journal":
            source = UNCOUNTED_JOURNAL
        elif kind in ("roth_ira", "traditional_ira"):
            labelled = _labelled_year(t.description, day)
            if labelled is not None:
                tax_year, source = labelled, "schwab label"
            else:
                tax_year = day.year
                source = "contribution label" if inflow == "contribution" else "calendar year"
        deposits.append(
            Deposit(
                day,
                t.account_alias,
                kind,
                t.net_amount,
                tax_year,
                source,
                t.activity_id,
                schwab_type=t.type,
                description=t.description,
            )
        )
    for a in adjustments:
        if a.activity_id:
            continue  # already applied to its Schwab deposit
        kind = account_kinds.get(a.account_alias, "unknown")
        deposits.append(Deposit(a.day, a.account_alias, kind, a.amount, a.tax_year, "adjustment"))
    return sorted(deposits, key=lambda d: d.day)


def contribution_status(
    deposits: Sequence[Deposit], policy: ContributionsPolicy, as_of: date
) -> ContributionStatus:
    status = ContributionStatus(as_of=as_of, deposits=list(deposits))
    roth = [
        d
        for d in deposits
        if d.counted
        and d.day <= as_of  # ignore anything after the report date
        and d.account_kind == "roth_ira"
        and d.tax_year is not None
    ]
    # Open tax years only: the current one, plus last year's until its April 15 deadline.
    years = {as_of.year}
    if as_of <= date(as_of.year, 4, 15):
        years.add(as_of.year - 1)
    for year in sorted(years):
        contributed = sum((d.amount for d in roth if d.tax_year == year), ZERO)
        status.roth_years.append(
            RothYear(year, contributed, policy.roth_annual_limit_usd.get(year))
        )
    for ry in status.roth_years:
        if ry.limit is None:
            status.notes.append(
                f"No Roth limit set for {ry.tax_year} in your policy; add it to "
                "contributions.roth_annual_limit_usd once the IRS announces it."
            )
        elif ry.excess > 0:
            status.notes.append(
                f"⛔ Roth contributions for {ry.tax_year} are ${ry.excess:,.2f} over the "
                f"${ry.limit:,.0f} limit. Excess contributions are taxed 6% a year until "
                f"removed; ask Schwab about a 'removal of excess' before {ry.deadline:%b %d, %Y}."
            )
    recent = date(as_of.year - 1, 1, 1)
    unchecked = [
        d
        for d in deposits
        if not d.counted
        and d.day >= recent
        and d.account_kind in ("roth_ira", "traditional_ira")  # only IRAs have limits
    ]
    if unchecked:
        status.notes.append(
            f"{len(unchecked)} incoming journal(s) were not counted as deposits "
            "into an IRA (transfers inside the broker). If one was a contribution from your "
            "other account, add it in private/contributions.yaml."
        )
    status.next_deposit_to = _next_account(status, policy)
    return status


def _next_account(status: ContributionStatus, policy: ContributionsPolicy) -> str | None:
    current = next((r for r in status.roth_years if r.tax_year == status.as_of.year), None)
    for kind in policy.order:
        if kind != "roth_ira":
            return kind
        if current is not None and current.remaining is not None and current.remaining > 0:
            return kind
    return None
