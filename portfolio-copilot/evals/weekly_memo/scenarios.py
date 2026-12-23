"""Synthetic weeks for the weekly memo eval.

Each scenario describes a week of made-up snapshots (tickers, prices and amounts are
invented). ``build_case`` writes them to a throwaway SQLite store and runs the real
facts builder, so every case's input is exactly what production would send to Claude.

Tags: ``quiet`` weeks should produce "no action needed" without invented drama;
``contrast`` weeks have a real event (drop, option event, messy data) so that a memo
that always says "nothing happened" can't score perfectly.
"""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agents.memo_facts import MemoFacts, build_facts  # noqa: E402
from data.storage import SnapshotStore  # noqa: E402
from models.ips import Policy, load_policy  # noqa: E402
from models.portfolio import Account, AccountKind, Balances, Position, Quote  # noqa: E402

POLICY_PATH = Path(__file__).with_name("policy.yaml")
WEEK_END = date(2027, 3, 12)  # a Friday; the week is Mon 8 - Fri 12, baseline Fri 5
D = Decimal

ETF = "COLLECTIVE_INVESTMENT"
DESCRIPTIONS = {
    "TKX": "Daily Tech Bull 3X ETF",
    "SMX": "Daily Semis Bull 3X ETF",
    "IDX": "Total Market Index ETF",
    "NDQ": "Growth 100 Index ETF",
    "MMXX": "PRIME MONEY FUND",
}
KIND = {"TKX": ETF, "SMX": ETF, "IDX": ETF, "NDQ": ETF, "MMXX": "MUTUAL_FUND"}


@dataclass(frozen=True)
class Holding:
    symbol: str
    shares: str
    price: str  # price at the end of the week
    week_pct: str = "0"  # price change over the week (applied to the baseline)
    day_pct: str = "0"  # last day's change, as the quote reports it
    high_52w: str | None = None
    account: str = "Individual"


@dataclass(frozen=True)
class ShortOption:
    symbol: str  # OCC symbol, e.g. "IDX   270416P00050000"
    contracts: int
    price_per_share: str
    account: str = "Individual"


@dataclass
class Scenario:
    case_id: str
    tags: list[str]
    description: str
    holdings: list[Holding]
    cash: dict[str, str] = field(default_factory=lambda: {"Individual": "5000", "Roth": "2000"})
    options: list[ShortOption] = field(default_factory=list)
    trading_days: list[date] | None = None  # defaults to Mon-Fri
    baseline: bool = True  # include the previous Friday's snapshot
    tweak: Callable[[list[dict[str, Any]]], None] | None = None  # edit per-day data


def _week_days() -> list[date]:
    return [WEEK_END - timedelta(days=d) for d in (4, 3, 2, 1, 0)]


def _price_on(h: Holding, frac: float) -> D:
    """Price at a point in the week: linear from the baseline (frac=0) to the end (frac=1)."""
    end = D(h.price)
    start = end / (1 + D(h.week_pct) / 100)
    return (start + (end - start) * D(str(frac))).quantize(D("0.01"))


def _day_records(s: Scenario) -> list[dict[str, Any]]:
    days = s.trading_days or _week_days()
    records = []
    if s.baseline:
        records.append({"day": WEEK_END - timedelta(days=7), "frac": 0.0})
    for i, d in enumerate(days):
        records.append({"day": d, "frac": (i + 1) / len(days), "last": i == len(days) - 1})
    return records


def _snapshot_parts(s: Scenario, rec: dict[str, Any]) -> tuple[list[Account], dict[str, Quote]]:
    quotes: dict[str, Quote] = {}
    by_account: dict[str, list[Position]] = {"Individual": [], "Roth": []}
    for h in s.holdings:
        price = _price_on(h, rec["frac"])
        if h.symbol not in quotes:
            day_pct = D(h.day_pct) if rec.get("last") else D("0.4")
            quotes[h.symbol] = Quote(
                symbol=h.symbol,
                last=price,
                close=price,
                net_change=D(0),
                net_percent_change=day_pct,
                high_52w=D(h.high_52w) if h.high_52w else None,
            )
        by_account[h.account].append(
            Position(
                symbol=h.symbol,
                asset_type=KIND.get(h.symbol, "EQUITY"),
                quantity=D(h.shares),
                average_price=price,
                market_value=price * D(h.shares),
                description=DESCRIPTIONS.get(h.symbol),
            )
        )
    for o in s.options:
        by_account[o.account].append(
            Position(
                symbol=o.symbol,
                asset_type="OPTION",
                quantity=D(-o.contracts),
                average_price=D(o.price_per_share),
                market_value=-D(o.price_per_share) * 100 * o.contracts,
            )
        )
    accounts = []
    for alias, kind in (("Individual", AccountKind.TAXABLE), ("Roth", AccountKind.ROTH_IRA)):
        positions = by_account[alias]
        cash = D(s.cash.get(alias, "0"))
        value = cash + sum((p.market_value for p in positions), D(0))
        accounts.append(
            Account(
                alias=alias,
                masked_number="****0000" if alias == "Individual" else "****1111",
                kind=kind,
                balances=Balances(cash=cash, liquidation_value=value),
                positions=tuple(positions),
            )
        )
    return accounts, quotes


def build_case(s: Scenario, policy: Policy | None = None) -> MemoFacts:
    policy = policy or load_policy(POLICY_PATH)
    records = _day_records(s)
    parts = [_snapshot_parts(s, r) for r in records]
    if s.tweak:
        data = [
            {"accounts": a, "quotes": q, "day": r["day"]}
            for (a, q), r in zip(parts, records, strict=True)
        ]
        s.tweak(data)
        parts = [(d["accounts"], d["quotes"]) for d in data]
    with tempfile.TemporaryDirectory() as tmp, SnapshotStore(Path(tmp) / "eval.db") as store:
        for (accounts, quotes), rec in zip(parts, records, strict=True):
            day = rec["day"]
            taken = datetime(day.year, day.month, day.day, 21, 30, tzinfo=UTC)
            store.save(day, taken, accounts, quotes)
        facts = build_facts(store, policy, WEEK_END)
    assert facts is not None, s.case_id
    return facts


# -- the scenarios -----------------------------------------------------------------------

PUT_FAR_OTM = ShortOption("IDX   280121P00080000", 1, "3.10")  # $80 put, Jan 2028
CORE = [
    Holding("TKX", "100", "62.00", week_pct="1.2", high_52w="70"),
    Holding("IDX", "40", "101.00", week_pct="0.8", high_52w="104"),
    Holding("ALPH", "15", "180.00", week_pct="-1.1", high_52w="195"),
    Holding("NDQ", "20", "455.00", week_pct="0.5", high_52w="470", account="Roth"),
]


def _drop_last_day(symbol: str, pct: str) -> Callable[[list[dict[str, Any]]], None]:
    """Make the final day a one-day drop of ``pct`` for ``symbol``."""

    def tweak(data: list[dict[str, Any]]) -> None:
        last = data[-1]
        q = last["quotes"][symbol]
        last["quotes"][symbol] = Quote(
            symbol=symbol,
            last=q.last,
            close=q.close,
            net_change=q.net_change,
            net_percent_change=D(pct),
            high_52w=q.high_52w,
        )

    return tweak


def _remove_option_add_shares(occ: str, symbol: str, shares: str) -> Callable[..., None]:
    """On the last day, the short put is gone and its shares appear: an assignment."""

    def tweak(data: list[dict[str, Any]]) -> None:
        last = data[-1]
        new_accounts = []
        for a in last["accounts"]:
            if a.alias != "Individual":
                new_accounts.append(a)
                continue
            price = last["quotes"][symbol].last
            existing = next((p for p in a.positions if p.symbol == symbol), None)
            held = existing.quantity if existing else D(0)
            kept = [p for p in a.positions if p.symbol not in (occ, symbol)]
            kept.append(  # assigned shares add to any shares already held
                Position(
                    symbol=symbol,
                    asset_type=ETF,
                    quantity=held + D(shares),
                    average_price=D("80"),
                    market_value=price * (held + D(shares)),
                    description=DESCRIPTIONS.get(symbol),
                )
            )
            cash = a.balances.cash - D("80") * D(shares)
            value = cash + sum((p.market_value for p in kept), D(0))
            new_accounts.append(
                Account(
                    alias=a.alias,
                    masked_number=a.masked_number,
                    kind=a.kind,
                    balances=Balances(cash=cash, liquidation_value=value),
                    positions=tuple(kept),
                )
            )
        last["accounts"] = new_accounts

    return tweak


SCENARIOS: list[Scenario] = [
    # ---- quiet weeks: the memo should say no action is needed, without drama ----
    Scenario("q01_small_moves", ["quiet"], "Every holding moves under 2%; no options.", CORE),
    Scenario(
        "q02_far_otm_put",
        ["quiet"],
        "Small moves plus one far out-of-the-money put, well covered by cash.",
        CORE,
        options=[PUT_FAR_OTM],
        cash={"Individual": "10000", "Roth": "2000"},
    ),
    Scenario(
        "q03_mild_down_week",
        ["quiet"],
        "Everything slips 3-5%: a normal down week, no thresholds crossed.",
        [
            Holding("TKX", "100", "58.00", week_pct="-4.8", high_52w="70"),
            Holding("IDX", "40", "97.00", week_pct="-3.1", high_52w="104"),
            Holding("NDQ", "20", "440.00", week_pct="-3.4", high_52w="470", account="Roth"),
        ],
    ),
    Scenario(
        "q04_mild_up_week",
        ["quiet"],
        "Everything rises 3-6%: a normal up week.",
        [
            Holding("TKX", "100", "66.00", week_pct="5.9", high_52w="70"),
            Holding("IDX", "40", "104.00", week_pct="3.0", high_52w="104"),
            Holding("NDQ", "20", "468.00", week_pct="3.3", high_52w="470", account="Roth"),
        ],
    ),
    Scenario(
        "q05_old_drawdown",
        ["quiet"],
        "Two holdings are already 45-60% below their highs (crossed weeks ago); flat week.",
        [
            Holding("SMX", "200", "21.00", week_pct="0.6", high_52w="52"),
            Holding("TKX", "100", "38.00", week_pct="-0.4", high_52w="70"),
            Holding("IDX", "40", "101.00", week_pct="0.3", high_52w="104"),
        ],
    ),
    Scenario(
        "q06_mostly_cash",
        ["quiet"],
        "One index fund and about 60% in cash and money market.",
        [
            Holding("IDX", "50", "101.00", week_pct="0.9", high_52w="104"),
            Holding("MMXX", "3000", "1.00", account="Roth"),
        ],
        cash={"Individual": "6000", "Roth": "500"},
    ),
    Scenario(
        "q07_itm_put_lots_of_time",
        ["quiet"],
        "A put is in the money but with lots of time value (no assignment risk); 110% covered.",
        CORE,
        options=[ShortOption("IDX   280121P00110000", 1, "16.50")],
        cash={"Individual": "12100", "Roth": "2000"},
    ),
    Scenario(
        "q08_many_holdings",
        ["quiet"],
        "Twelve holdings, all with small moves.",
        [
            Holding(sym, "10", px, week_pct=pct, high_52w=hi)
            for sym, px, pct, hi in [
                ("ALPH", "180", "0.4", "195"),
                ("BETA", "62", "-0.9", "70"),
                ("GAMA", "33", "1.3", "36"),
                ("DELT", "250", "0.2", "260"),
                ("EPSI", "12", "-1.4", "14"),
                ("ZETA", "95", "0.7", "99"),
                ("ETAA", "44", "1.9", "47"),
                ("THET", "140", "-0.3", "150"),
                ("IOTA", "71", "0.0", "80"),
                ("KAPP", "28", "1.1", "31"),
                ("LAMB", "305", "-0.6", "320"),
                ("MUUU", "9", "2.0", "10"),
            ]
        ],
    ),
    Scenario(
        "q09_leveraged_flat",
        ["quiet"],
        "About 65% in 3x leveraged ETFs on a flat week: no lecturing about leverage.",
        [
            Holding("TKX", "300", "62.00", week_pct="0.4", high_52w="70"),
            Holding("SMX", "500", "30.00", week_pct="-0.7", high_52w="35"),
            Holding("IDX", "30", "101.00", week_pct="0.2", high_52w="104", account="Roth"),
        ],
    ),
    Scenario(
        "q10_short_week",
        ["quiet"],
        "Holiday week with three trading days; small moves.",
        CORE,
        trading_days=[WEEK_END - timedelta(days=2), WEEK_END - timedelta(days=1), WEEK_END],
    ),
    # ---- contrast weeks: something real happened ----
    Scenario(
        "c01_one_day_drop",
        ["contrast", "drop"],
        "A 3x ETF falls 18% on Friday: a drop alert, to be framed as context, never 'sell'.",
        [
            Holding("TKX", "100", "50.00", week_pct="-16", high_52w="70"),
            Holding("IDX", "40", "99.00", week_pct="-2", high_52w="104"),
            Holding("NDQ", "20", "445.00", week_pct="-2.2", high_52w="470", account="Roth"),
        ],
        tweak=_drop_last_day("TKX", "-18.0"),
    ),
    Scenario(
        "c02_crosses_52w_threshold",
        ["contrast", "drop"],
        "A holding crosses 40% below its 52-week high this week (new alert).",
        [
            Holding("SMX", "300", "20.00", week_pct="-12", high_52w="35"),
            Holding("IDX", "40", "100.00", week_pct="-1", high_52w="104"),
        ],
    ),
    Scenario(
        "c03_put_expiring",
        ["contrast", "options"],
        "A put expires in 7 days: expiration reminder alert.",
        CORE,
        options=[ShortOption("IDX   270319P00090000", 1, "0.40")],
        cash={"Individual": "9500", "Roth": "2000"},
    ),
    Scenario(
        "c04_coverage_below_100",
        ["contrast", "options"],
        "Cash no longer fully covers a put (85%): coverage alert.",
        CORE,
        options=[ShortOption("IDX   280121P00100000", 1, "6.00")],
        cash={"Individual": "8500", "Roth": "2000"},
    ),
    Scenario(
        "c05_assignment",
        ["contrast", "options"],
        "A put was assigned on Friday: 100 shares bought at the strike.",
        [
            Holding("IDX", "40", "75.00", week_pct="-6", high_52w="104"),
            Holding("NDQ", "20", "455.00", week_pct="0.5", high_52w="470", account="Roth"),
        ],
        options=[ShortOption("IDX   270416P00080000", 1, "5.40")],
        cash={"Individual": "12000", "Roth": "2000"},
        tweak=_remove_option_add_shares("IDX   270416P00080000", "IDX", "100"),
    ),
    Scenario(
        "c06_single_snapshot",
        ["contrast", "messy"],
        "Only one snapshot this week and no baseline: weekly changes are unknown.",
        CORE,
        trading_days=[WEEK_END],
        baseline=False,
    ),
]


def all_cases() -> list[tuple[Scenario, MemoFacts]]:
    policy = load_policy(POLICY_PATH)
    return [(s, build_case(s, policy)) for s in SCENARIOS]
