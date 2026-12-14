"""Classify positions: options (OCC symbols), money market funds, leverage."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from models.portfolio import Position

# OCC option symbol: root padded to 6 chars, YYMMDD, C/P, strike x 1000 (8 digits).
_OCC = re.compile(r"^(?P<root>[A-Z0-9.]{1,6})\s*(?P<ymd>\d{6})(?P<cp>[CP])(?P<strike>\d{8})$")
_LEVERAGE = re.compile(r"\b([23])x\b", re.IGNORECASE)


@dataclass(frozen=True)
class OptionContract:
    underlying: str
    expiration: date
    right: str  # "put" or "call"
    strike: Decimal

    @property
    def is_put(self) -> bool:
        return self.right == "put"


def parse_option_symbol(symbol: str) -> OptionContract | None:
    match = _OCC.match(symbol.strip().upper())
    if not match:
        return None
    ymd = match["ymd"]
    return OptionContract(
        underlying=match["root"],
        expiration=date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:])),
        right="put" if match["cp"] == "P" else "call",
        strike=Decimal(match["strike"]) / 1000,
    )


def is_money_market(position: Position) -> bool:
    if position.asset_type not in ("MUTUAL_FUND", "CASH_EQUIVALENT"):
        return False
    description = (position.description or "").upper()
    return position.symbol.upper().endswith("XX") or "MONEY" in description


def leverage(position: Position) -> int:
    """Daily leverage factor from the fund description (1 if not leveraged)."""
    description = position.description or ""
    match = _LEVERAGE.search(description)
    if match:
        return int(match.group(1))
    if "ULTRAPRO" in description.upper():
        return 3
    if "ULTRA" in description.upper():
        return 2
    return 1
