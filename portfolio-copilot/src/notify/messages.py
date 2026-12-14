"""Text for routine #system messages. No balances or holdings go in these."""

from __future__ import annotations

from datetime import datetime

from broker.schwab_readonly import TOKEN_LIFETIME_DAYS
from data.snapshot import SnapshotResult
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


def alerts_message(market_date: object, findings: list[Finding]) -> str:
    lines = [f"⚠️ Portfolio alerts for {market_date}"]
    lines += [f"• {f.message}" for f in findings]
    lines.append("_Decision support only, not financial advice._")
    return "\n".join(lines)
