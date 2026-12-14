"""Portfolio checks against the Investment Policy Statement. Pure Python, no LLM.

Input: the latest snapshot, the one before it (for "crossed a threshold"
logic, so a lasting condition alerts once rather than daily), the portfolio's
peak value, and the policy. Output: holding weights, open short options, put
cash coverage per account, and a list of findings:

- ALERT  -> posted to #alerts (deduplicated per day and per holding)
- WATCH  -> shown in the weekly memo
- INFO   -> shown in the weekly memo for context

Drops are always framed as context or a possible buying opportunity, never as
a reason to sell (per the policy).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from data.storage import StoredSnapshot
from models.ips import Policy
from models.portfolio import Account, Position
from signals.instruments import OptionContract, is_money_market, leverage, parse_option_symbol

SHARES_PER_CONTRACT = 100
FINAL_EXPIRY_REMINDERS = (7, 1)  # in addition to the policy's reminder window
DROP_FRAMING = (
    "Per your policy this is context, not a sell signal. No action needed; "
    "it may be a buying opportunity if it fits your plan."
)
ZERO = Decimal(0)


class Severity(StrEnum):
    INFO = "info"
    WATCH = "watch"
    ALERT = "alert"


@dataclass(frozen=True)
class Finding:
    check: str
    severity: Severity
    message: str
    key: str  # dedup key; drop alerts share "holding:<SYMBOL>" (max one per holding per day)
    account_alias: str | None = None
    symbol: str | None = None


@dataclass(frozen=True)
class HoldingWeight:
    symbol: str
    pct_of_total: Decimal
    kind: str  # stock, etf, fund, money_market
    leverage: int


@dataclass(frozen=True)
class ShortOption:
    account_alias: str
    account_kind: str
    contract: OptionContract
    contracts: int
    price_per_share: Decimal
    underlying_price: Decimal | None
    days_to_expiry: int

    @property
    def intrinsic(self) -> Decimal | None:
        if self.underlying_price is None:
            return None
        c = self.contract
        diff = c.strike - self.underlying_price if c.is_put else self.underlying_price - c.strike
        return max(diff, ZERO)

    @property
    def time_value(self) -> Decimal | None:
        intrinsic = self.intrinsic
        return None if intrinsic is None else self.price_per_share - intrinsic

    @property
    def in_the_money(self) -> bool:
        intrinsic = self.intrinsic
        return intrinsic is not None and intrinsic > 0

    @property
    def label(self) -> str:
        c = self.contract
        return f"{c.underlying} {c.expiration:%d %b %Y} ${c.strike:,.2f} {c.right.upper()}"


@dataclass
class Analysis:
    market_date: date
    weights: list[HoldingWeight] = field(default_factory=list)
    cash_pct: Decimal = ZERO
    options_pct: Decimal = ZERO  # short options are a liability, so usually negative
    short_options: list[ShortOption] = field(default_factory=list)
    put_coverage_pct: dict[str, Decimal] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    def by_severity(self, severity: Severity) -> list[Finding]:
        return [f for f in self.findings if f.severity is severity]


# -- helpers ---------------------------------------------------------------------


def _pct(part: Decimal, whole: Decimal) -> Decimal:
    return part / whole * 100 if whole else ZERO


def _kind(p: Position) -> str:
    if is_money_market(p):
        return "money_market"
    if p.asset_type == "EQUITY":
        return "stock"
    if p.asset_type == "COLLECTIVE_INVESTMENT":
        return "etf"
    return "fund"


def _cash_like(account: Account) -> Decimal:
    mm = sum((p.market_value for p in account.positions if is_money_market(p)), ZERO)
    return account.balances.cash + account.balances.money_market + mm


def _shares(account: Account, symbol: str) -> Decimal:
    return sum(
        (p.quantity for p in account.positions if p.symbol == symbol and p.asset_type != "OPTION"),
        ZERO,
    )


def _short_options(snap: StoredSnapshot) -> list[ShortOption]:
    found: list[ShortOption] = []
    for account in snap.accounts:
        for p in account.positions:
            contract = parse_option_symbol(p.symbol) if p.asset_type == "OPTION" else None
            if contract is None or p.quantity >= 0:
                continue
            contracts = int(-p.quantity)
            quote = snap.quotes.get(contract.underlying)
            found.append(
                ShortOption(
                    account_alias=account.alias,
                    account_kind=account.kind.value,
                    contract=contract,
                    contracts=contracts,
                    price_per_share=abs(p.market_value) / (contracts * SHARES_PER_CONTRACT),
                    underlying_price=quote.last if quote else None,
                    days_to_expiry=(contract.expiration - snap.market_date).days,
                )
            )
    return found


def _early_assignment_likely(o: ShortOption) -> bool:
    """Deep in the money with almost no time value left (puts), or ITM calls near expiry."""
    if not o.in_the_money or o.time_value is None:
        return False
    if o.contract.is_put:
        return o.time_value <= max(Decimal("0.10"), o.contract.strike * Decimal("0.005"))
    return o.days_to_expiry <= 5


# -- main entry point -----------------------------------------------------------


def analyze(
    current: StoredSnapshot,
    previous: StoredSnapshot | None,
    policy: Policy,
    peak_total: Decimal | None = None,
) -> Analysis:
    result = Analysis(market_date=current.market_date)
    total = current.total_value
    _weights(current, total, policy, result)
    result.short_options = _short_options(current)
    previous_options = _short_options(previous) if previous else []
    _long_options(current, result)
    _put_coverage(current, policy, result)
    _covered_calls(current, policy, result)
    _expirations(result.short_options, previous_options, policy, result)
    _assignment_risk(result.short_options, previous_options, policy, result)
    if previous is not None and policy.options.alerts.assignment_detected:
        _closed_options(current, previous, previous_options, result)
    _drops(current, previous, policy, result)
    _portfolio_drawdown(current, previous, policy, peak_total, result)
    return result


def _weights(snap: StoredSnapshot, total: Decimal, policy: Policy, out: Analysis) -> None:
    values: dict[str, Decimal] = defaultdict(Decimal)
    meta: dict[str, Position] = {}
    cash = ZERO
    options = ZERO
    for account in snap.accounts:
        cash += account.balances.cash + account.balances.money_market
        for p in account.positions:
            if p.asset_type == "OPTION":
                options += p.market_value
                continue
            values[p.symbol] += p.market_value
            meta.setdefault(p.symbol, p)
    out.cash_pct = _pct(cash, total)
    out.options_pct = _pct(options, total)
    out.weights = sorted(
        (
            HoldingWeight(sym, _pct(v, total), _kind(meta[sym]), leverage(meta[sym]))
            for sym, v in values.items()
        ),
        key=lambda w: -w.pct_of_total,
    )
    limits = policy.holdings.concentration_limits or {}
    for w in out.weights:
        limit = limits.get("single_stock") if w.kind == "stock" else limits.get("single_etf")
        if limit is not None and w.kind in ("stock", "etf") and w.pct_of_total > limit:
            out.findings.append(
                Finding(
                    "concentration",
                    Severity.WATCH,
                    f"{w.symbol} is {w.pct_of_total:.1f}% of the portfolio "
                    f"(policy limit {limit}%). Consider directing new deposits elsewhere.",
                    key=f"concentration:{w.symbol}",
                    symbol=w.symbol,
                )
            )


def _long_options(snap: StoredSnapshot, out: Analysis) -> None:
    for account in snap.accounts:
        for p in account.positions:
            if p.asset_type == "OPTION" and p.quantity > 0:
                out.findings.append(
                    Finding(
                        "long_option",
                        Severity.ALERT,
                        f"{account.alias} holds a long option ({p.description or p.symbol}). "
                        "Your policy never buys options; please check this position.",
                        key=f"long_option:{account.alias}:{p.symbol}",
                        account_alias=account.alias,
                        symbol=p.symbol,
                    )
                )


def _put_coverage(snap: StoredSnapshot, policy: Policy, out: Analysis) -> None:
    by_account = {a.alias: a for a in snap.accounts}
    owed: dict[str, Decimal] = defaultdict(Decimal)
    for o in out.short_options:
        if o.contract.is_put:
            owed[o.account_alias] += o.contract.strike * o.contracts * SHARES_PER_CONTRACT
    minimum = policy.options.min_put_cash_coverage_pct
    for alias, obligation in owed.items():
        coverage = _pct(_cash_like(by_account[alias]), obligation)
        out.put_coverage_pct[alias] = coverage
        if coverage < minimum and policy.options.alerts.cash_coverage_below_100:
            out.findings.append(
                Finding(
                    "put_coverage",
                    Severity.ALERT,
                    f"{alias}: cash and money market cover {coverage:.0f}% of what you'd owe "
                    f"if every short put were assigned (policy minimum {minimum:.0f}%). "
                    "The puts are no longer fully cash-secured.",
                    key=f"put_coverage:{alias}",
                    account_alias=alias,
                )
            )


def _covered_calls(snap: StoredSnapshot, policy: Policy, out: Analysis) -> None:
    if not policy.options.alerts.covered_call_check:
        return
    by_account = {a.alias: a for a in snap.accounts}
    needed: dict[tuple[str, str], int] = defaultdict(int)
    for o in out.short_options:
        if not o.contract.is_put:
            needed[(o.account_alias, o.contract.underlying)] += o.contracts * SHARES_PER_CONTRACT
    for (alias, underlying), shares_needed in needed.items():
        owned = _shares(by_account[alias], underlying)
        if owned < shares_needed:
            out.findings.append(
                Finding(
                    "covered_call",
                    Severity.ALERT,
                    f"{alias}: short calls on {underlying} need {shares_needed} shares but the "
                    f"account holds {owned:,.0f}. Part of the position is uncovered.",
                    key=f"covered_call:{alias}:{underlying}",
                    account_alias=alias,
                    symbol=underlying,
                )
            )


def _option_key(o: ShortOption) -> tuple[str, OptionContract]:
    return (o.account_alias, o.contract)


def _expirations(
    current: list[ShortOption], previous: list[ShortOption], policy: Policy, out: Analysis
) -> None:
    window = policy.options.alerts.expiration_reminder_days
    marks = sorted({window, *FINAL_EXPIRY_REMINDERS}, reverse=True)
    before = {_option_key(o): o.days_to_expiry for o in previous}
    for o in current:
        if o.days_to_expiry < 0 or o.days_to_expiry > window:
            continue
        prior = before.get(_option_key(o))
        crossed = [m for m in marks if o.days_to_expiry <= m and (prior is None or prior > m)]
        severity = Severity.ALERT if crossed else Severity.WATCH
        out.findings.append(
            Finding(
                "expiration",
                severity,
                f"{o.account_alias}: {o.contracts} x {o.label} expires in {o.days_to_expiry} "
                "days. Decide whether to let it expire, close it, or roll it.",
                key=f"expiration:{o.account_alias}:{o.label}:{min(crossed, default=0)}",
                account_alias=o.account_alias,
                symbol=o.contract.underlying,
            )
        )


def _assignment_risk(
    current: list[ShortOption], previous: list[ShortOption], policy: Policy, out: Analysis
) -> None:
    before = {_option_key(o): _early_assignment_likely(o) for o in previous}
    for o in current:
        if not o.in_the_money:
            continue
        likely = _early_assignment_likely(o) and policy.options.alerts.early_assignment_risk
        newly = likely and not before.get(_option_key(o), False)
        what = (
            f"buy {o.contracts * SHARES_PER_CONTRACT} {o.contract.underlying} shares at "
            f"${o.contract.strike:,.2f}"
            if o.contract.is_put
            else f"sell {o.contracts * SHARES_PER_CONTRACT} shares at ${o.contract.strike:,.2f}"
        )
        if likely:
            message = (
                f"{o.account_alias}: early assignment is likely on {o.contracts} x {o.label} "
                f"(in the money, about ${o.time_value:,.2f} per share of time value left). "
                f"If assigned you {what}."
            )
        else:
            message = (
                f"{o.account_alias}: {o.contracts} x {o.label} is in the money "
                f"(underlying ${o.underlying_price:,.2f}, time value ${o.time_value:,.2f} per "
                f"share). If assigned you {what}."
            )
        out.findings.append(
            Finding(
                "assignment_risk",
                Severity.ALERT if newly else (Severity.WATCH if likely else Severity.INFO),
                message,
                key=f"assignment_risk:{o.account_alias}:{o.label}",
                account_alias=o.account_alias,
                symbol=o.contract.underlying,
            )
        )


def _closed_options(
    current: StoredSnapshot,
    previous: StoredSnapshot,
    previous_options: list[ShortOption],
    out: Analysis,
) -> None:
    now = {_option_key(o): o.contracts for o in out.short_options}
    accounts_now = {a.alias: a for a in current.accounts}
    accounts_before = {a.alias: a for a in previous.accounts}
    for o in previous_options:
        gone = o.contracts - now.get(_option_key(o), 0)
        if gone <= 0 or o.account_alias not in accounts_now:
            continue
        shares = gone * SHARES_PER_CONTRACT
        delta = _shares(accounts_now[o.account_alias], o.contract.underlying) - _shares(
            accounts_before[o.account_alias], o.contract.underlying
        )
        expected = shares if o.contract.is_put else -shares
        if delta == expected:
            verb = "bought" if o.contract.is_put else "sold (called away)"
            check, severity = "assignment", Severity.ALERT
            message = (
                f"{o.account_alias}: {gone} x {o.label} was assigned. You {verb} {shares} "
                f"{o.contract.underlying} shares at ${o.contract.strike:,.2f}."
            )
        elif o.contract.expiration < current.market_date:
            check, severity = "expired", Severity.INFO
            message = f"{o.account_alias}: {gone} x {o.label} expired. You kept the premium."
        else:
            check, severity = "closed", Severity.INFO
            message = f"{o.account_alias}: {gone} x {o.label} was closed."
        out.findings.append(
            Finding(
                check,
                severity,
                message,
                key=f"{check}:{o.account_alias}:{o.label}",
                account_alias=o.account_alias,
                symbol=o.contract.underlying,
            )
        )


def _below_high(last: Decimal, high: Decimal | None) -> Decimal | None:
    return (high - last) / high * 100 if high else None


def _drops(
    current: StoredSnapshot, previous: StoredSnapshot | None, policy: Policy, out: Analysis
) -> None:
    held = {w.symbol for w in out.weights if w.kind != "money_market"}
    daily_limit = policy.alerts.holding_daily_drop_pct
    high_limit = policy.alerts.holding_below_52w_high_pct
    context = current.quotes.get("QQQ")
    context_note = f" (QQQ {context.net_percent_change:+.1f}% today)" if context else ""
    for symbol in sorted(held):
        quote = current.quotes.get(symbol)
        if quote is None:
            continue
        if quote.net_percent_change <= -daily_limit:
            out.findings.append(
                Finding(
                    "daily_drop",
                    Severity.ALERT,
                    f"{symbol} fell {abs(quote.net_percent_change):.1f}% today{context_note}. "
                    + DROP_FRAMING,
                    key=f"holding:{symbol}",
                    symbol=symbol,
                )
            )
        below = _below_high(quote.last, quote.high_52w)
        if below is None or below < high_limit:
            continue
        prior_quote = previous.quotes.get(symbol) if previous else None
        prior = _below_high(prior_quote.last, prior_quote.high_52w) if prior_quote else None
        crossed = prior is not None and prior < high_limit
        out.findings.append(
            Finding(
                "below_52w_high",
                Severity.ALERT if crossed else Severity.INFO,
                f"{symbol} is {below:.0f}% below its 52-week high. " + DROP_FRAMING,
                key=f"holding:{symbol}",
                symbol=symbol,
            )
        )


def _portfolio_drawdown(
    current: StoredSnapshot,
    previous: StoredSnapshot | None,
    policy: Policy,
    peak_total: Decimal | None,
    out: Analysis,
) -> None:
    if not peak_total or peak_total <= 0:
        return
    limit = policy.alerts.portfolio_below_peak_pct
    drawdown = (peak_total - current.total_value) / peak_total * 100
    if drawdown < limit:
        return
    prior = (peak_total - previous.total_value) / peak_total * 100 if previous else None
    crossed = prior is not None and prior < limit
    out.findings.append(
        Finding(
            "portfolio_drawdown",
            Severity.ALERT if crossed else Severity.INFO,
            f"The whole portfolio is {drawdown:.0f}% below its peak "
            "(deposits since the peak make the true drop larger). " + DROP_FRAMING,
            key="portfolio_drawdown",
        )
    )
