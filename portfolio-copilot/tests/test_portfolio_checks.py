"""Portfolio checks on synthetic snapshots (made-up symbols and amounts)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from data.storage import SnapshotStore, StoredSnapshot
from models.ips import Policy, load_policy
from models.portfolio import Account, AccountKind, Balances, Position, Quote
from signals.instruments import is_money_market, leverage, parse_option_symbol
from signals.portfolio_checks import Severity, analyze
from test_ips import options_dict


def _policy() -> Policy:
    data = options_dict()
    data["alerts"].update(  # middle thresholds: 15% day, 40% off high, 20% portfolio
        holding_daily_drop_pct=15, holding_below_52w_high_pct=40, portfolio_below_peak_pct=20
    )
    return Policy.from_dict(data)


POLICY = _policy()
EXAMPLE_POLICY = load_policy(Path(__file__).resolve().parents[1] / "config" / "ips.example.yaml")
DAY = date(2027, 3, 1)
PUT = "FAKE  270416P00050000"  # FAKE 16 Apr 2027 $50 put
CALL = "FAKE  270416C00060000"  # FAKE 16 Apr 2027 $60 call
D = Decimal


def pos(
    symbol: str, qty: str, value: str, asset: str = "EQUITY", desc: str | None = None
) -> Position:
    return Position(
        symbol=symbol,
        asset_type=asset,
        quantity=D(qty),
        average_price=D(1),
        market_value=D(value),
        description=desc,
    )


def quote(symbol: str, last: str, pct: str = "0", high: str | None = None) -> Quote:
    return Quote(
        symbol=symbol,
        last=D(last),
        close=D(last),
        net_change=D(0),
        net_percent_change=D(pct),
        high_52w=D(high) if high else None,
    )


def snap(
    positions: list[Position],
    *,
    cash: str = "10000",
    quotes: list[Quote] | None = None,
    day: date = DAY,
    total: str | None = None,
    kind: AccountKind = AccountKind.ROTH_IRA,
) -> StoredSnapshot:
    value = D(total) if total else D(cash) + sum((p.market_value for p in positions), D(0))
    account = Account(
        alias="Roth",
        masked_number="****1111",
        kind=kind,
        balances=Balances(cash=D(cash), liquidation_value=value),
        positions=tuple(positions),
    )
    return StoredSnapshot(
        market_date=day,
        taken_at=datetime(day.year, day.month, day.day, 21, tzinfo=UTC),
        accounts=(account,),
        quotes={q.symbol: q for q in quotes or []},
    )


def checks(result: Any, check: str) -> list[Any]:
    return [f for f in result.findings if f.check == check]


# -- instruments -----------------------------------------------------------------


def test_parse_option_symbol() -> None:
    c = parse_option_symbol(PUT)
    assert c is not None
    assert (c.underlying, c.expiration, c.right, c.strike) == (
        "FAKE",
        date(2027, 4, 16),
        "put",
        D(50),
    )
    assert parse_option_symbol("FAKE") is None
    call = parse_option_symbol("AB 280121C00012500")
    assert call is not None and call.strike == D("12.5") and call.right == "call"


def test_money_market_and_leverage_detection() -> None:
    assert is_money_market(pos("FAKXX", "1", "1", "MUTUAL_FUND"))
    assert is_money_market(pos("ABC", "1", "1", "MUTUAL_FUND", "PRIME MONEY FUND"))
    assert not is_money_market(pos("ABC", "1", "1", "MUTUAL_FUND", "GROWTH FUND"))
    assert leverage(pos("X", "1", "1", "COLLECTIVE_INVESTMENT", "Daily Tech Bull 3X ETF")) == 3
    assert leverage(pos("X", "1", "1", "COLLECTIVE_INVESTMENT", "2x Long Single Stock")) == 2
    assert leverage(pos("X", "1", "1", "COLLECTIVE_INVESTMENT", "UltraPro Index")) == 3
    assert leverage(pos("X", "1", "1", "COLLECTIVE_INVESTMENT", "Total Market ETF")) == 1


# -- weights and coverage -----------------------------------------------------------


def test_weights_cash_and_no_limits() -> None:
    s = snap(
        [pos("AAA", "10", "6000"), pos("BBB", "10", "4000", "COLLECTIVE_INVESTMENT")], cash="0"
    )
    result = analyze(s, None, POLICY)
    assert [(w.symbol, w.pct_of_total, w.kind) for w in result.weights] == [
        ("AAA", D(60), "stock"),
        ("BBB", D(40), "etf"),
    ]
    assert result.findings == []  # policy has no concentration limits


def test_concentration_limits_when_policy_sets_them() -> None:
    s = snap([pos("AAA", "10", "6000"), pos("BBB", "10", "4000")], cash="0")
    found = checks(analyze(s, None, EXAMPLE_POLICY), "concentration")
    assert {f.symbol for f in found} == {"AAA", "BBB"}  # single_stock limit is 10%
    assert all(f.severity is Severity.WATCH for f in found)


def test_put_fully_covered_by_cash_and_money_market() -> None:
    s = snap(
        [pos(PUT, "-2", "-600", "OPTION"), pos("FAKXX", "1", "4000", "MUTUAL_FUND")],
        cash="6000",
        quotes=[quote("FAKE", "55")],
    )
    result = analyze(s, None, POLICY)
    total = sum((w.pct_of_total for w in result.weights), D(0))
    assert total + result.cash_pct + result.options_pct == D(100)  # weights add up
    assert result.options_pct < 0
    assert result.put_coverage_pct == {"Roth": D(100)}  # 10,000 owed, 6,000 + 4,000 held
    assert checks(result, "put_coverage") == []


def test_put_coverage_below_policy_alerts() -> None:
    s = snap([pos(PUT, "-2", "-600", "OPTION")], cash="9000", quotes=[quote("FAKE", "55")])
    (finding,) = checks(analyze(s, None, POLICY), "put_coverage")
    assert finding.severity is Severity.ALERT
    assert "90%" in finding.message


def test_uncovered_call_alerts_and_covered_call_passes() -> None:
    covered = snap([pos(CALL, "-1", "-200", "OPTION"), pos("FAKE", "100", "5500")])
    assert checks(analyze(covered, None, POLICY), "covered_call") == []
    short = snap([pos(CALL, "-2", "-400", "OPTION"), pos("FAKE", "150", "8250")])
    (finding,) = checks(analyze(short, None, POLICY), "covered_call")
    assert finding.severity is Severity.ALERT and "need 200 shares" in finding.message


def test_long_option_is_flagged() -> None:
    s = snap([pos(CALL, "1", "200", "OPTION")])
    (finding,) = checks(analyze(s, None, POLICY), "long_option")
    assert finding.severity is Severity.ALERT


# -- expirations and assignment ----------------------------------------------------------


def _put_snap(day: date, underlying: str = "55", option_value: str = "-200") -> StoredSnapshot:
    return snap(
        [pos(PUT, "-1", option_value, "OPTION")], day=day, quotes=[quote("FAKE", underlying)]
    )


def test_expiration_reminder_fires_when_crossing_marks() -> None:
    expiry = date(2027, 4, 16)
    day30 = _put_snap(date(2027, 3, 17))  # 30 days left
    day31 = _put_snap(date(2027, 3, 16))
    day29 = _put_snap(date(2027, 3, 18))
    assert (expiry - day30.market_date).days == 30
    crossed = checks(analyze(day30, day31, POLICY), "expiration")[0]
    assert crossed.severity is Severity.ALERT and "expires in 30 days" in crossed.message
    later = checks(analyze(day29, day30, POLICY), "expiration")[0]
    assert later.severity is Severity.WATCH  # still in window, no new mark crossed
    week = checks(analyze(_put_snap(date(2027, 4, 9)), day29, POLICY), "expiration")[0]
    assert week.severity is Severity.ALERT  # 7-day mark
    first_run = checks(analyze(day29, None, POLICY), "expiration")[0]
    assert first_run.severity is Severity.ALERT
    far = _put_snap(date(2027, 1, 4))
    assert checks(analyze(far, None, POLICY), "expiration") == []


def test_early_assignment_risk_levels() -> None:
    # $50 put, underlying $30: intrinsic $20; option worth $20.05/share -> tiny time value
    deep = _put_snap(date(2027, 1, 4), underlying="30", option_value="-2005")
    first = checks(analyze(deep, None, POLICY), "assignment_risk")[0]
    assert first.severity is Severity.ALERT and "early assignment is likely" in first.message
    again = checks(analyze(deep, deep, POLICY), "assignment_risk")[0]
    assert again.severity is Severity.WATCH  # already flagged; don't alert daily
    # ITM but with $3 of time value -> context only
    itm = _put_snap(date(2027, 1, 4), underlying="45", option_value="-800")
    info = checks(analyze(itm, None, POLICY), "assignment_risk")[0]
    assert info.severity is Severity.INFO and "in the money" in info.message
    otm = _put_snap(date(2027, 1, 4), underlying="60", option_value="-100")
    assert checks(analyze(otm, None, POLICY), "assignment_risk") == []


def test_assignment_detected_from_snapshot_diff() -> None:
    before = snap([pos(PUT, "-2", "-1000", "OPTION")], quotes=[quote("FAKE", "40")])
    after = snap([pos("FAKE", "200", "8000")], cash="0", quotes=[quote("FAKE", "40")])
    (finding,) = checks(analyze(after, before, POLICY), "assignment")
    assert finding.severity is Severity.ALERT
    assert "You bought 200 FAKE shares at $50.00" in finding.message


def test_expired_and_closed_options() -> None:
    before = snap([pos(PUT, "-1", "-10", "OPTION")], day=date(2027, 4, 16))
    expired = snap([], day=date(2027, 4, 19))
    assert checks(analyze(expired, before, POLICY), "expired")[0].severity is Severity.INFO
    early = snap([], day=date(2027, 3, 2))
    assert checks(analyze(early, _put_snap(DAY), POLICY), "closed")[0].severity is Severity.INFO


# -- drops -------------------------------------------------------------------------------


def test_daily_drop_alert_is_framed_as_context() -> None:
    s = snap(
        [pos("AAA", "10", "1000")], quotes=[quote("AAA", "100", "-16"), quote("QQQ", "1", "-4")]
    )
    (finding,) = checks(analyze(s, None, POLICY), "daily_drop")
    assert finding.severity is Severity.ALERT
    assert finding.key == "holding:AAA"
    assert "QQQ -4.0% today" in finding.message
    assert "not a sell signal" in finding.message
    calm = snap([pos("AAA", "10", "1000")], quotes=[quote("AAA", "100", "-14.9")])
    assert checks(analyze(calm, None, POLICY), "daily_drop") == []


def test_52_week_high_alerts_once_when_crossed() -> None:
    def at(last: str) -> StoredSnapshot:
        return snap([pos("AAA", "10", "1000")], quotes=[quote("AAA", last, high="100")])

    crossed = checks(analyze(at("55"), at("65"), POLICY), "below_52w_high")[0]
    assert crossed.severity is Severity.ALERT and "45% below" in crossed.message
    staying = checks(analyze(at("54"), at("55"), POLICY), "below_52w_high")[0]
    assert staying.severity is Severity.INFO
    assert checks(analyze(at("65"), None, POLICY), "below_52w_high") == []


def test_portfolio_drawdown_crossing() -> None:
    peak = D("10000")
    prev = snap([], cash="8500")
    now = snap([], cash="7900")
    (finding,) = checks(analyze(now, prev, POLICY, peak_total=peak), "portfolio_drawdown")
    assert finding.severity is Severity.ALERT and "21% below its peak" in finding.message
    still = checks(analyze(now, now, POLICY, peak_total=peak), "portfolio_drawdown")[0]
    assert still.severity is Severity.INFO
    assert checks(analyze(prev, None, POLICY, peak_total=peak), "portfolio_drawdown") == []


# -- storage helpers -----------------------------------------------------------------------


def test_peak_total_and_alert_dedup(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "p.db") as store:
        for day, cash in (
            (date(2027, 3, 1), "100"),
            (date(2027, 3, 2), "300"),
            (date(2027, 3, 3), "200"),
        ):
            s = snap([], cash=cash, day=day)
            store.save(day, s.taken_at, s.accounts, {})
        assert store.peak_total(date(2027, 3, 1)) == D(100)
        assert store.peak_total(date(2027, 3, 3)) == D(300)
        now = datetime(2027, 3, 3, tzinfo=UTC)
        assert store.record_alert(date(2027, 3, 3), "holding:AAA", now)
        assert not store.record_alert(date(2027, 3, 3), "holding:AAA", now)
        assert store.alert_sent(date(2027, 3, 3), "holding:AAA")
        assert not store.alert_sent(date(2027, 3, 4), "holding:AAA")


@pytest.mark.parametrize("value", ["-0", "0"])
def test_empty_portfolio_is_quiet(value: str) -> None:
    assert analyze(snap([], cash=value, total="0"), None, POLICY).findings == []
