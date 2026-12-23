"""Value accounts at the official close instead of live after-hours prices.

Schwab's position values and account totals are live: after 4:00 PM they keep
moving with after-hours trades until 8 PM. A daily snapshot should describe the
close, so each stock or ETF is re-valued at its regular-session closing price and
the account total and day P&L are corrected by the same difference. Options,
cash and money market funds are left exactly as Schwab reports them. Pure
functions, no I/O.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from models.portfolio import Account, Position, Quote

# Asset types priced by the regular session. Anything else (options, mutual and
# money market funds, unknown types) is left as reported: fail closed.
CLOSE_PRICED = frozenset({"EQUITY", "ETF", "COLLECTIVE_INVESTMENT"})


def _at_close(position: Position, quotes: dict[str, Quote]) -> Position:
    quote = quotes.get(position.symbol)
    if position.asset_type not in CLOSE_PRICED or quote is None or not quote.at_close:
        return position
    value = position.quantity * quote.last
    delta = value - position.market_value
    return replace(position, market_value=value, day_pnl=position.day_pnl + delta)


def value_at_close(accounts: list[Account], quotes: dict[str, Quote]) -> list[Account]:
    """Accounts with stocks and ETFs valued at the regular-session close."""
    out = []
    for a in accounts:
        positions = tuple(_at_close(p, quotes) for p in a.positions)
        delta = sum(
            (
                new.market_value - old.market_value
                for new, old in zip(positions, a.positions, strict=True)
            ),
            Decimal(0),
        )
        balances = replace(a.balances, liquidation_value=a.balances.liquidation_value + delta)
        out.append(replace(a, positions=positions, balances=balances))
    return out
