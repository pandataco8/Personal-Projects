"""SQLite storage for daily portfolio snapshots and posted weekly memos.

The database lives in the gitignored ``private/`` folder and is created
owner-only. Only masked account numbers are stored. Money is stored as TEXT
so ``Decimal`` values round-trip exactly.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from models.portfolio import Account, AccountKind, Balances, Position, Quote

SCHEMA_VERSION = 2  # 2: memos table (memo history)

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS snapshots (
    id          INTEGER PRIMARY KEY,
    market_date TEXT NOT NULL UNIQUE,   -- YYYY-MM-DD, US Eastern trading day
    taken_at    TEXT NOT NULL           -- ISO 8601 with offset
);

CREATE TABLE IF NOT EXISTS account_snapshots (
    snapshot_id       INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    alias             TEXT NOT NULL,
    masked_number     TEXT NOT NULL,
    kind              TEXT NOT NULL,
    cash              TEXT NOT NULL,
    money_market      TEXT NOT NULL,
    liquidation_value TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, alias)
);

CREATE TABLE IF NOT EXISTS position_snapshots (
    snapshot_id   INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    alias         TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    asset_type    TEXT NOT NULL,
    description   TEXT,
    quantity      TEXT NOT NULL,
    average_price TEXT NOT NULL,
    market_value  TEXT NOT NULL,
    day_pnl       TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, alias, symbol)
);

CREATE TABLE IF NOT EXISTS quote_snapshots (
    snapshot_id        INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    symbol             TEXT NOT NULL,
    last               TEXT NOT NULL,
    close              TEXT NOT NULL,
    net_change         TEXT NOT NULL,
    net_percent_change TEXT NOT NULL,
    high_52w           TEXT,
    low_52w            TEXT,
    PRIMARY KEY (snapshot_id, symbol)
);

CREATE TABLE IF NOT EXISTS alerts_sent (
    market_date TEXT NOT NULL,
    alert_key   TEXT NOT NULL,
    sent_at     TEXT NOT NULL,
    PRIMARY KEY (market_date, alert_key)
);

-- Every weekly memo actually posted, append-only (a re-post adds a row).
CREATE TABLE IF NOT EXISTS memos (
    id              INTEGER PRIMARY KEY,
    week_end        TEXT NOT NULL,   -- YYYY-MM-DD, the market day the memo covers
    posted_at       TEXT NOT NULL,   -- ISO 8601 with offset
    memo_text       TEXT NOT NULL,   -- the full message as posted (after redaction)
    summary_text    TEXT,            -- Claude's part only; NULL if facts-only
    facts_text      TEXT NOT NULL,   -- the exact facts Claude was given
    model           TEXT,            -- model that answered; NULL if no AI
    prompt_sha      TEXT,            -- which version of the memo prompt
    input_tokens    INTEGER,
    output_tokens   INTEGER,
    cost_usd        TEXT,            -- Decimal as TEXT
    fallback_reason TEXT,            -- why the AI part was missing, if it was
    run_id          TEXT             -- links to the run log
);
CREATE INDEX IF NOT EXISTS memos_by_week ON memos (week_end);
"""


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


@dataclass(frozen=True)
class StoredMemo:
    id: int
    week_end: date
    posted_at: datetime
    memo_text: str
    summary_text: str | None
    facts_text: str
    model: str | None
    prompt_sha: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    fallback_reason: str | None
    run_id: str | None


_MEMO_COLUMNS = (
    "id, week_end, posted_at, memo_text, summary_text, facts_text, model, prompt_sha,"
    " input_tokens, output_tokens, cost_usd, fallback_reason, run_id"
)


def _memo(row: tuple[object, ...]) -> StoredMemo:
    (id_, week_end, posted_at, memo_text, summary_text, facts_text, model, prompt_sha,
     input_tokens, output_tokens, cost_usd, fallback_reason, run_id) = row  # fmt: skip
    return StoredMemo(
        id=int(str(id_)),
        week_end=date.fromisoformat(str(week_end)),
        posted_at=datetime.fromisoformat(str(posted_at)),
        memo_text=str(memo_text),
        summary_text=None if summary_text is None else str(summary_text),
        facts_text=str(facts_text),
        model=None if model is None else str(model),
        prompt_sha=None if prompt_sha is None else str(prompt_sha),
        input_tokens=None if input_tokens is None else int(str(input_tokens)),
        output_tokens=None if output_tokens is None else int(str(output_tokens)),
        cost_usd=_dec(None if cost_usd is None else str(cost_usd)),
        fallback_reason=None if fallback_reason is None else str(fallback_reason),
        run_id=None if run_id is None else str(run_id),
    )


@dataclass(frozen=True)
class StoredSnapshot:
    market_date: date
    taken_at: datetime
    accounts: tuple[Account, ...]
    quotes: dict[str, Quote]

    @property
    def total_value(self) -> Decimal:
        return sum((a.balances.liquidation_value for a in self.accounts), Decimal("0"))


class SnapshotStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not self.path.exists():
                # Create the file owner-only before SQLite writes anything to it.
                fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
                os.close(fd)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SnapshotStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._conn:
            yield self._conn

    def _migrate(self) -> None:
        with self._tx() as c:
            c.executescript(SCHEMA)
            row = c.execute("SELECT version FROM schema_version").fetchone()
            if row is None:
                c.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
            elif row[0] == 1:
                # 1 -> 2 adds the memos table, which the script above just created.
                # Existing snapshot tables are unchanged.
                c.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
            elif row[0] != SCHEMA_VERSION:
                raise RuntimeError(f"unsupported snapshot schema version {row[0]}")

    def schema_version(self) -> int:
        return int(self._conn.execute("SELECT version FROM schema_version").fetchone()[0])

    def save(
        self,
        market_date: date,
        taken_at: datetime,
        accounts: Sequence[Account],
        quotes: dict[str, Quote],
    ) -> int:
        """Save one snapshot per market day; re-running the same day replaces it."""
        with self._tx() as c:
            c.execute("DELETE FROM snapshots WHERE market_date = ?", (market_date.isoformat(),))
            cur = c.execute(
                "INSERT INTO snapshots (market_date, taken_at) VALUES (?, ?)",
                (market_date.isoformat(), taken_at.isoformat()),
            )
            snapshot_id = cur.lastrowid
            assert snapshot_id is not None
            for a in accounts:
                c.execute(
                    "INSERT INTO account_snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        snapshot_id,
                        a.alias,
                        a.masked_number,
                        a.kind.value,
                        _text(a.balances.cash),
                        _text(a.balances.money_market),
                        _text(a.balances.liquidation_value),
                    ),
                )
                c.executemany(
                    "INSERT INTO position_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            snapshot_id,
                            a.alias,
                            p.symbol,
                            p.asset_type,
                            p.description,
                            _text(p.quantity),
                            _text(p.average_price),
                            _text(p.market_value),
                            _text(p.day_pnl),
                        )
                        for p in a.positions
                    ],
                )
            c.executemany(
                "INSERT INTO quote_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        snapshot_id,
                        q.symbol,
                        _text(q.last),
                        _text(q.close),
                        _text(q.net_change),
                        _text(q.net_percent_change),
                        _text(q.high_52w),
                        _text(q.low_52w),
                    )
                    for q in quotes.values()
                ],
            )
        return snapshot_id

    def peak_total(self, up_to: date) -> Decimal | None:
        """Highest total value (all accounts) on any snapshot day up to ``up_to``."""
        rows = self._conn.execute(
            "SELECT s.market_date, a.liquidation_value FROM snapshots s"
            " JOIN account_snapshots a ON a.snapshot_id = s.id WHERE s.market_date <= ?",
            (up_to.isoformat(),),
        )
        totals: dict[str, Decimal] = {}
        for day, value in rows:
            totals[day] = totals.get(day, Decimal(0)) + Decimal(value)
        return max(totals.values(), default=None)

    def record_alert(self, market_date: date, key: str, sent_at: datetime) -> bool:
        """Remember an alert; False if the same alert was already sent that day."""
        with self._tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO alerts_sent VALUES (?, ?, ?)",
                (market_date.isoformat(), key, sent_at.isoformat()),
            )
        return cur.rowcount == 1

    def alert_sent(self, market_date: date, key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM alerts_sent WHERE market_date = ? AND alert_key = ?",
            (market_date.isoformat(), key),
        ).fetchone()
        return row is not None

    # -- memo history -----------------------------------------------------------------

    def save_memo(
        self,
        *,
        week_end: date,
        posted_at: datetime,
        memo_text: str,
        facts_text: str,
        summary_text: str | None = None,
        model: str | None = None,
        prompt_sha: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: Decimal | None = None,
        fallback_reason: str | None = None,
        run_id: str | None = None,
    ) -> int:
        """Record a posted memo. Append-only: posting the same week again adds a row."""
        with self._tx() as c:
            cur = c.execute(
                "INSERT INTO memos (week_end, posted_at, memo_text, summary_text, facts_text,"
                " model, prompt_sha, input_tokens, output_tokens, cost_usd, fallback_reason,"
                " run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    week_end.isoformat(),
                    posted_at.isoformat(),
                    memo_text,
                    summary_text,
                    facts_text,
                    model,
                    prompt_sha,
                    input_tokens,
                    output_tokens,
                    _text(cost_usd),
                    fallback_reason,
                    run_id or None,
                ),
            )
        assert cur.lastrowid is not None
        return cur.lastrowid

    def memos(self, limit: int = 20) -> list[StoredMemo]:
        """Most recent posted memos first."""
        rows = self._conn.execute(
            f"SELECT {_MEMO_COLUMNS} FROM memos ORDER BY posted_at DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [_memo(r) for r in rows]

    def memo(self, memo_id: int) -> StoredMemo | None:
        row = self._conn.execute(
            f"SELECT {_MEMO_COLUMNS} FROM memos WHERE id = ?", (memo_id,)
        ).fetchone()
        return None if row is None else _memo(row)

    def latest_memo(self, week_end: date) -> StoredMemo | None:
        """The newest memo posted for ``week_end`` (re-posts replace nothing)."""
        row = self._conn.execute(
            f"SELECT {_MEMO_COLUMNS} FROM memos WHERE week_end = ?"
            " ORDER BY posted_at DESC, id DESC LIMIT 1",
            (week_end.isoformat(),),
        ).fetchone()
        return None if row is None else _memo(row)

    # -- snapshots ------------------------------------------------------------------

    def market_dates(self) -> list[date]:
        rows = self._conn.execute("SELECT market_date FROM snapshots ORDER BY market_date")
        return [date.fromisoformat(r[0]) for r in rows]

    def load(self, market_date: date) -> StoredSnapshot | None:
        c = self._conn
        snap = c.execute(
            "SELECT id, taken_at FROM snapshots WHERE market_date = ?",
            (market_date.isoformat(),),
        ).fetchone()
        if snap is None:
            return None
        snapshot_id, taken_at = snap
        positions: dict[str, list[Position]] = {}
        for row in c.execute(
            "SELECT alias, symbol, asset_type, description, quantity, average_price,"
            " market_value, day_pnl FROM position_snapshots WHERE snapshot_id = ?"
            " ORDER BY rowid",
            (snapshot_id,),
        ):
            alias, symbol, asset_type, description, qty, avg, value, pnl = row
            positions.setdefault(alias, []).append(
                Position(
                    symbol=symbol,
                    asset_type=asset_type,
                    description=description,
                    quantity=Decimal(qty),
                    average_price=Decimal(avg),
                    market_value=Decimal(value),
                    day_pnl=Decimal(pnl),
                )
            )
        accounts = tuple(
            Account(
                alias=alias,
                masked_number=masked,
                kind=AccountKind(kind),
                balances=Balances(
                    cash=Decimal(cash),
                    money_market=Decimal(mm),
                    liquidation_value=Decimal(liq),
                ),
                positions=tuple(positions.get(alias, [])),
            )
            for alias, masked, kind, cash, mm, liq in c.execute(
                "SELECT alias, masked_number, kind, cash, money_market, liquidation_value"
                " FROM account_snapshots WHERE snapshot_id = ? ORDER BY rowid",
                (snapshot_id,),
            )
        )
        quotes = {
            symbol: Quote(
                symbol=symbol,
                last=Decimal(last),
                close=Decimal(close),
                net_change=Decimal(chg),
                net_percent_change=Decimal(pct),
                high_52w=_dec(hi),
                low_52w=_dec(lo),
            )
            for symbol, last, close, chg, pct, hi, lo in c.execute(
                "SELECT symbol, last, close, net_change, net_percent_change, high_52w, low_52w"
                " FROM quote_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            )
        }
        return StoredSnapshot(
            market_date=market_date,
            taken_at=datetime.fromisoformat(taken_at),
            accounts=accounts,
            quotes=quotes,
        )
