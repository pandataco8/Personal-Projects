"""Investment Policy Statement: the rules every agent judges against.

The real policy lives in ``private/ips.yaml`` (gitignored); a generic example
is committed at ``config/ips.example.yaml``. Loading is strict: unknown keys
and invalid values raise, so a typo can't silently weaken a rule.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

OPTION_STRATEGIES = frozenset({"cash_secured_put", "covered_call"})
ACCOUNT_KINDS = frozenset({"taxable", "roth_ira", "traditional_ira"})
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class PolicyError(ValueError):
    """The policy file is missing, malformed, or breaks a hard rule."""


def _section(raw: Mapping[str, Any], name: str, allowed: set[str]) -> Mapping[str, Any]:
    value = raw.get(name)
    if not isinstance(value, Mapping):
        raise PolicyError(f"'{name}' section is missing or not a mapping")
    unknown = set(value) - allowed
    if unknown:
        raise PolicyError(f"unknown keys in '{name}': {sorted(unknown)}")
    return value


def _pct(value: Any, name: str) -> Decimal:
    number = Decimal(str(value))
    if not 0 < number <= 100:
        raise PolicyError(f"{name} must be a percentage between 0 and 100")
    return number


def _none_or_pcts(value: Any, name: str) -> dict[str, Decimal] | None:
    if value in (None, "none"):
        return None
    if not isinstance(value, Mapping):
        raise PolicyError(f"{name} must be 'none' or a mapping of percentages")
    return {str(k): _pct(v, f"{name}.{k}") for k, v in value.items()}


@dataclass(frozen=True)
class HoldingsPolicy:
    allowed: frozenset[str]
    target_allocation: dict[str, Decimal] | None
    concentration_limits: dict[str, Decimal] | None
    rebalancing: str


@dataclass(frozen=True)
class OptionAlerts:
    cash_coverage_below_100: bool
    expiration_reminder_days: int
    early_assignment_risk: bool
    assignment_detected: bool
    covered_call_check: bool


@dataclass(frozen=True)
class OptionsPolicy:
    allowed_strategies: frozenset[str]
    max_expiration_months: int
    accounts: frozenset[str]
    min_put_cash_coverage_pct: Decimal
    alerts: OptionAlerts

    @property
    def enabled(self) -> bool:
        return bool(self.allowed_strategies)


@dataclass(frozen=True)
class ContributionsPolicy:
    approx_monthly_usd: Decimal
    order: tuple[str, ...]
    roth_annual_limit_usd: dict[int, Decimal]
    suggestions: str


@dataclass(frozen=True)
class AlertPolicy:
    holding_daily_drop_pct: Decimal
    holding_below_52w_high_pct: Decimal
    portfolio_below_peak_pct: Decimal
    max_alerts_per_holding_per_day: int


@dataclass(frozen=True)
class TaxPolicy:
    wash_sale_warnings: bool
    holding_period_reminder_days: int | None
    harvest_min_loss_usd: Decimal | None
    year_end_summary_month: int | None


@dataclass(frozen=True)
class SchedulePolicy:
    weekly_memo_day: str
    weekly_memo_time: time
    monthly_report_day: int
    quarterly_review: bool


@dataclass(frozen=True)
class Policy:
    version: int
    holdings: HoldingsPolicy
    options: OptionsPolicy
    contributions: ContributionsPolicy
    alerts: AlertPolicy
    tax: TaxPolicy
    schedule: SchedulePolicy
    profile: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Policy:
        if raw.get("version") != 1:
            raise PolicyError("unsupported or missing policy version (expected 1)")
        top = {"version", "profile", "holdings", "options", "contributions", "alerts", "tax",
               "schedule"}  # fmt: skip
        unknown = set(raw) - top
        if unknown:
            raise PolicyError(f"unknown top-level keys: {sorted(unknown)}")
        return cls(
            version=1,
            profile={str(k): str(v) for k, v in (raw.get("profile") or {}).items()},
            holdings=_holdings(raw),
            options=_options(raw),
            contributions=_contributions(raw),
            alerts=_alerts(raw),
            tax=_tax(raw),
            schedule=_schedule(raw),
        )


def _holdings(raw: Mapping[str, Any]) -> HoldingsPolicy:
    h = _section(
        raw,
        "holdings",
        {"allowed", "bonds", "focus", "target_allocation", "concentration_limits", "rebalancing"},
    )
    return HoldingsPolicy(
        allowed=frozenset(h.get("allowed") or []),
        target_allocation=_none_or_pcts(h.get("target_allocation"), "target_allocation"),
        concentration_limits=_none_or_pcts(h.get("concentration_limits"), "concentration_limits"),
        rebalancing=str(h.get("rebalancing", "none")),
    )


def _options(raw: Mapping[str, Any]) -> OptionsPolicy:
    o = _section(
        raw,
        "options",
        {
            "allowed_strategies",
            "max_expiration_months",
            "accounts",
            "min_put_cash_coverage_pct",
            "never",
            "alerts",
        },
    )
    strategies = frozenset(o.get("allowed_strategies") or [])
    if not strategies <= OPTION_STRATEGIES:
        raise PolicyError(f"only {sorted(OPTION_STRATEGIES)} are allowed, got {sorted(strategies)}")
    accounts = frozenset(o.get("accounts") or [])
    if not accounts <= ACCOUNT_KINDS:
        raise PolicyError(f"unknown account kinds in options.accounts: {sorted(accounts)}")
    months = int(o.get("max_expiration_months", 0))
    if strategies and not 1 <= months <= 36:
        raise PolicyError("max_expiration_months must be between 1 and 36")
    coverage = Decimal(str(o.get("min_put_cash_coverage_pct", 100)))
    if coverage < 100:
        raise PolicyError("cash-secured puts require at least 100% cash coverage")
    a = o.get("alerts") or {}
    return OptionsPolicy(
        allowed_strategies=strategies,
        max_expiration_months=months,
        accounts=accounts,
        min_put_cash_coverage_pct=coverage,
        alerts=OptionAlerts(
            cash_coverage_below_100=bool(a.get("cash_coverage_below_100", True)),
            expiration_reminder_days=int(a.get("expiration_reminder_days", 30)),
            early_assignment_risk=bool(a.get("early_assignment_risk", True)),
            assignment_detected=bool(a.get("assignment_detected", True)),
            covered_call_check=bool(a.get("covered_call_check", True)),
        ),
    )


def _contributions(raw: Mapping[str, Any]) -> ContributionsPolicy:
    c = _section(
        raw,
        "contributions",
        {"approx_monthly_usd", "order", "roth_annual_limit_usd", "suggestions"},
    )
    order = tuple(c.get("order") or [])
    if not set(order) <= ACCOUNT_KINDS:
        raise PolicyError(f"unknown account kinds in contributions.order: {list(order)}")
    return ContributionsPolicy(
        approx_monthly_usd=Decimal(str(c.get("approx_monthly_usd", 0))),
        order=order,
        roth_annual_limit_usd={
            int(year): Decimal(str(limit))
            for year, limit in (c.get("roth_annual_limit_usd") or {}).items()
        },
        suggestions=str(c.get("suggestions", "none")),
    )


def _alerts(raw: Mapping[str, Any]) -> AlertPolicy:
    a = _section(
        raw,
        "alerts",
        {
            "framing",
            "holding_daily_drop_pct",
            "holding_below_52w_high_pct",
            "portfolio_below_peak_pct",
            "max_alerts_per_holding_per_day",
        },
    )
    if a.get("framing", "context_or_opportunity") != "context_or_opportunity":
        raise PolicyError("alerts.framing must be context_or_opportunity (never a sell signal)")
    return AlertPolicy(
        holding_daily_drop_pct=_pct(a["holding_daily_drop_pct"], "holding_daily_drop_pct"),
        holding_below_52w_high_pct=_pct(
            a["holding_below_52w_high_pct"], "holding_below_52w_high_pct"
        ),
        portfolio_below_peak_pct=_pct(a["portfolio_below_peak_pct"], "portfolio_below_peak_pct"),
        max_alerts_per_holding_per_day=int(a.get("max_alerts_per_holding_per_day", 1)),
    )


def _tax(raw: Mapping[str, Any]) -> TaxPolicy:
    t = _section(
        raw,
        "tax",
        {
            "wash_sale_warnings",
            "holding_period_reminders",
            "tax_loss_harvesting",
            "year_end_summary",
        },
    )
    if t.get("wash_sale_warnings") is not True:
        raise PolicyError("wash_sale_warnings must be true (required by project rules)")
    hp = t.get("holding_period_reminders") or {}
    tlh = t.get("tax_loss_harvesting") or {}
    ye = t.get("year_end_summary") or {}
    return TaxPolicy(
        wash_sale_warnings=True,
        holding_period_reminder_days=(
            int(hp.get("days_before_one_year", 30)) if hp.get("enabled") else None
        ),
        harvest_min_loss_usd=(
            Decimal(str(tlh.get("min_loss_usd", 500))) if tlh.get("enabled") else None
        ),
        year_end_summary_month=int(ye.get("month", 12)) if ye.get("enabled") else None,
    )


def _schedule(raw: Mapping[str, Any]) -> SchedulePolicy:
    s = _section(raw, "schedule", {"weekly_memo", "monthly_report", "quarterly_review"})
    memo = s.get("weekly_memo") or {}
    day = str(memo.get("day", "sunday")).lower()
    if day not in WEEKDAYS:
        raise PolicyError(f"schedule.weekly_memo.day must be one of {WEEKDAYS}")
    monthly = int((s.get("monthly_report") or {}).get("day_of_month", 1))
    if not 1 <= monthly <= 28:
        raise PolicyError("schedule.monthly_report.day_of_month must be 1-28")
    return SchedulePolicy(
        weekly_memo_day=day,
        weekly_memo_time=time.fromisoformat(str(memo.get("time", "18:00"))),
        monthly_report_day=monthly,
        quarterly_review=bool(s.get("quarterly_review", True)),
    )


def load_policy(path: Path | str) -> Policy:
    path = Path(path)
    if not path.exists():
        raise PolicyError(f"policy file not found: {path}")
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, Mapping):
        raise PolicyError("policy file must be a YAML mapping")
    return Policy.from_dict(raw)
