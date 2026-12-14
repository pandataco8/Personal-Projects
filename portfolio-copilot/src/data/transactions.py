"""Fetch transaction history in chunks the broker accepts (Schwab: max one year)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from broker.base import Broker
from models.portfolio import Transaction

CHUNK = timedelta(days=360)


def fetch_transactions(
    broker: Broker, aliases: Iterable[str], start: datetime, end: datetime
) -> list[Transaction]:
    if end <= start:
        raise ValueError("end must be after start")
    found: dict[tuple[str, str], Transaction] = {}
    for alias in aliases:
        cursor = start
        while cursor < end:
            stop = min(cursor + CHUNK, end)
            for t in broker.get_transactions(alias, cursor, stop):
                found[(alias, t.activity_id)] = t  # chunk edges can repeat a transaction
            cursor = stop
    return sorted(found.values(), key=lambda t: t.time)
