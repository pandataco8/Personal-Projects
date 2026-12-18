"""Text for Discord messages.

#system messages are status only (no balances or holdings). The daily close
message for #daily is the one routine message with account values, at the
owner's request; it shows masked account numbers only.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from broker.schwab_readonly import TOKEN_LIFETIME_DAYS
from data.snapshot import SnapshotResult
from data.storage import StoredSnapshot
from signals.portfolio_checks import Finding

LOGIN_WARN_DAYS = 6.0


def login_needs_attention(token_age_days: float) -> bool:
    return token_age_days >= LOGIN_WARN_DAYS


def login_status(token_age_days: float) -> str:
    left = TOKEN_LIFETIME_DAYS - token_age_days
    if left <= 0:
        return "⛔ Schwab login has expired. Run `login` to reconnect."
    if token_age_days >= LOGIN_WARN_DAYS:
        hours = max(int(left * 24), 0)
        return f"⚠️ Schwab login expires in about {hours} hours. Run `login` soon."
    return f"Schwab login is {token_age_days:.1f} days old (expires after 7)."


def online_message(now: datetime, token_age_days: float | None) -> str:
    lines = [f"✅ Portfolio Copilot online ({now:%a %b %d, %I:%M %p %Z})"]
    if token_age_days is not None:
        lines.append(login_status(token_age_days))
    return "\n".join(lines)


def snapshot_message(result: SnapshotResult, token_age_days: float) -> str:
    if result.skipped:
        head = f"📷 No snapshot for {result.market_date}: {result.skipped.value}."
    else:
        head = (
            f"📷 Snapshot saved for {result.market_date}: "
            f"{result.accounts} accounts, {result.positions} positions."
        )
    return f"{head}\n{login_status(token_age_days)}"


def error_message(what: str, error: BaseException) -> str:
    # Only the exception type: messages from libraries could contain details.
    return f"❌ {what} failed ({type(error).__name__}). Check the server logs."


def _rules_triggered(count: int) -> str:
    return f"{count} rule{'s' if count != 1 else ''} triggered"


def alerts_message(market_date: object, findings: list[Finding]) -> str:
    lines = [f"🚨 **URGENT: {_rules_triggered(len(findings))}** · {market_date}"]
    lines += [f"• {f.message}" for f in findings]
    lines.append("_Decision support only, not financial advice._")
    return "\n".join(lines)


def _usd(value: Decimal, *, signed: bool = False) -> str:
    sign = ("+" if value >= 0 else "-") if signed else ("-" if value < 0 else "")
    return f"{sign}${abs(value):,.2f}"


def day_change(snapshot: StoredSnapshot) -> Decimal:
    """Today's market gain or loss: the sum of Schwab's per-position day P&L.

    Deposits, withdrawals and cash sweeps are not market moves, so they are left
    out (comparing totals with yesterday's snapshot would count them).
    """
    return sum((p.day_pnl for a in snapshot.accounts for p in a.positions), Decimal(0))


def daily_close_message(snapshot: StoredSnapshot, alerts: list[Finding]) -> str:
    """Post-close summary for #daily: total and per-account value and today's change."""
    total = snapshot.total_value
    change = day_change(snapshot)
    start = total - change
    pct = f", {change / start * 100:+.2f}%" if start > 0 else ""
    icon = "📈" if change >= 0 else "📉"
    lines = [
        f"{icon} **Market closed · {snapshot.market_date:%a %b %d, %Y}**",
        f"Total: **{_usd(total)}** ({_usd(change, signed=True)}{pct} today)",
    ]
    for a in snapshot.accounts:
        account_change = sum((p.day_pnl for p in a.positions), Decimal(0))
        lines.append(
            f"• {a.alias} {a.masked_number}: {_usd(a.balances.liquidation_value)} "
            f"({_usd(account_change, signed=True)})"
        )
    if alerts:
        lines.append("")
        lines.append(f"🚨 **URGENT: {_rules_triggered(len(alerts))}** (details in #alerts)")
        lines += [f"• {f.message}" for f in alerts]
    else:
        lines.append("✅ No rules triggered. No action needed.")
    lines.append("_Decision support only, not financial advice._")
    return "\n".join(lines)
