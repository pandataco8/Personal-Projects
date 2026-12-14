"""US equity market calendar (NYSE), aware of holidays and early closes."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

EASTERN = ZoneInfo("America/New_York")
_NYSE = mcal.get_calendar("NYSE")


def market_close(day: date) -> datetime | None:
    """The session close for ``day`` in US Eastern time, or None if the market is closed."""
    schedule = _NYSE.schedule(start_date=day, end_date=day)
    if schedule.empty:
        return None
    close: datetime = schedule.iloc[0]["market_close"].to_pydatetime()
    return close.astimezone(EASTERN)


def is_trading_day(day: date) -> bool:
    return market_close(day) is not None


def today_eastern(now: datetime | None = None) -> date:
    return (now or datetime.now(EASTERN)).astimezone(EASTERN).date()
