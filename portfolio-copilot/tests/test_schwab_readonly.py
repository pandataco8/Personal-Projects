from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from broker.base import Broker
from broker.schwab_readonly import (
    SchwabError,
    SchwabReadOnlyBroker,
    parse_account_labels,
    token_age_days,
)
from fakes import FakeSchwabClient
from models.portfolio import AccountKind

LABELS = parse_account_labels("222:taxable:Brokerage,444:roth_ira:Roth")
START = datetime(2026, 3, 1, tzinfo=UTC)
END = datetime(2026, 3, 31, tzinfo=UTC)


@pytest.fixture
def client() -> FakeSchwabClient:
    return FakeSchwabClient()


@pytest.fixture
def broker(client: FakeSchwabClient) -> SchwabReadOnlyBroker:
    return SchwabReadOnlyBroker(client, LABELS)


def test_implements_broker_interface(broker: SchwabReadOnlyBroker) -> None:
    assert isinstance(broker, Broker)


def test_accounts_are_labelled_and_masked(broker: SchwabReadOnlyBroker) -> None:
    accounts = {a.alias: a for a in broker.get_accounts()}
    assert set(accounts) == {"Brokerage", "Roth"}

    taxable = accounts["Brokerage"]
    assert taxable.kind is AccountKind.TAXABLE
    assert taxable.masked_number == "****2222"
    assert taxable.balances.cash == Decimal("250.0")
    assert taxable.balances.liquidation_value == Decimal("5270.0")
    assert [p.symbol for p in taxable.positions] == ["FAKEETF", "ACME"]

    acme = taxable.positions[1]
    assert acme.quantity == Decimal("4.0")
    assert acme.cost_basis == Decimal("600.00")
    assert acme.unrealized_pnl == Decimal("-80.00")

    assert accounts["Roth"].kind is AccountKind.ROTH_IRA
    assert accounts["Roth"].kind.is_tax_advantaged


def test_full_account_number_never_leaks(broker: SchwabReadOnlyBroker) -> None:
    rendered = repr(broker.get_accounts())
    assert "11112222" not in rendered
    assert "33334444" not in rendered
    assert "FAKEHASH" not in rendered


def test_unlabelled_accounts_get_safe_default_alias(client: FakeSchwabClient) -> None:
    accounts = SchwabReadOnlyBroker(client).get_accounts()
    assert [a.alias for a in accounts] == ["account-222", "account-444"]
    assert all(a.kind is AccountKind.UNKNOWN for a in accounts)


def test_transactions_use_account_hash_and_parse_security(
    broker: SchwabReadOnlyBroker, client: FakeSchwabClient
) -> None:
    txns = broker.get_transactions("Brokerage", START, END)
    name, args, kwargs = client.calls[-1]
    assert name == "get_transactions"
    assert args[0].startswith("FAKEHASHTAXABLE")
    assert kwargs == {"start_date": START, "end_date": END}

    trade, deposit = txns
    assert trade.type == "TRADE"
    assert (trade.symbol, trade.quantity, trade.price) == ("ACME", Decimal("4.0"), Decimal("150.0"))
    assert trade.time == datetime(2026, 3, 2, 15, 30, tzinfo=UTC)
    assert deposit.symbol is None
    assert deposit.net_amount == Decimal("1000.0")


def test_transactions_reject_unknown_alias_and_bad_ranges(broker: SchwabReadOnlyBroker) -> None:
    with pytest.raises(SchwabError, match="unknown account alias"):
        broker.get_transactions("Nope", START, END)
    with pytest.raises(ValueError):
        broker.get_transactions("Brokerage", END, START)
    with pytest.raises(ValueError, match="one year"):
        broker.get_transactions("Brokerage", START - timedelta(days=400), END)


def test_quotes_skip_invalid_symbols(broker: SchwabReadOnlyBroker) -> None:
    quotes = broker.get_quotes(["ACME", "NOPE"])
    assert list(quotes) == ["ACME"]
    assert quotes["ACME"].last == Decimal("130.0")
    assert quotes["ACME"].high_52w == Decimal("190.0")
    assert broker.get_quotes([]) == {}


def test_daily_history(broker: SchwabReadOnlyBroker) -> None:
    candles = broker.get_daily_history("ACME", START, END)
    assert len(candles) == 2
    assert candles[0].close == Decimal("130.0")
    assert candles[0].at.tzinfo is UTC


def test_instruments(broker: SchwabReadOnlyBroker) -> None:
    (acme,) = broker.get_instruments(["ACME"])
    assert acme.description == "ACME SYNTHETIC CORP"


def test_market_hours(broker: SchwabReadOnlyBroker) -> None:
    hours = broker.get_market_hours(date(2026, 1, 5))
    assert hours.is_open
    assert hours.regular_start is not None and hours.regular_start.hour == 9
    assert hours.regular_end is not None and hours.regular_end.hour == 16


def test_http_errors_raise_without_details() -> None:
    broker = SchwabReadOnlyBroker(FakeSchwabClient(status_code=401), LABELS)
    with pytest.raises(SchwabError, match="HTTP 401") as exc:
        broker.get_accounts()
    assert "2222" not in str(exc.value)


def test_parse_account_labels_validation() -> None:
    assert parse_account_labels("") == {}
    assert parse_account_labels("123:taxable")["123"].alias == "taxable-123"
    with pytest.raises(ValueError):
        parse_account_labels("1234:taxable")
    with pytest.raises(ValueError):
        parse_account_labels("123:crypto")


def test_token_age_days(tmp_path: Path) -> None:
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"creation_timestamp": 1_000_000, "token": {}}))
    assert token_age_days(token, now=1_000_000 + 6 * 86400) == pytest.approx(6.0)


def test_client_is_not_publicly_reachable(broker: SchwabReadOnlyBroker) -> None:
    public = [name for name in dir(broker) if not name.startswith("_")]
    assert "client" not in public
    assert not any("order" in name.lower() for name in public)
