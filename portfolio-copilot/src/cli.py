"""Command line entry point.

    uv run python src/cli.py login      # one-time / weekly Schwab login (manual flow)
    uv run python src/cli.py holdings   # what do I own, what does it cost me
    uv run python src/cli.py snapshot   # save today's snapshot (after the close)
    uv run python src/cli.py snapshots  # list saved snapshots
    uv run python src/cli.py discord-test  # post "online" to #system
    uv run python src/cli.py login-check --notify  # remind in #system on day 6+
    uv run python src/cli.py analyze    # check the latest snapshot against your policy
    uv run python src/cli.py weekly-memo  # preview the weekly memo (--post to send)
    uv run python src/cli.py memos        # posted memos (--show ID for one in full)
    uv run python src/cli.py monthly-report  # Roth room and deposits (--post to send)
    uv run python src/cli.py runs       # recent runs and this month's AI spend

Holdings print only to your terminal. #system messages are status only (no
balances). `analyze --notify` also posts a close summary with account values to
#daily on trading days. Every Discord message is redacted.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, date, datetime
from decimal import Decimal

from agents.contributions import classify_deposits, contribution_status, load_adjustments
from agents.memo_facts import MemoFacts, build_facts
from agents.monthly_report import compose_monthly_report, month_bounds, previous_month
from agents.weekly_memo import (
    SYSTEM_PROMPT_SHA,
    MemoSummary,
    MemoUnavailable,
    compose_memo,
    summarize,
)
from broker.schwab_readonly import (
    TOKEN_LIFETIME_DAYS,
    SchwabReadOnlyBroker,
    connect,
    parse_account_labels,
    token_age_days,
)
from config import Settings
from data.market_calendar import EASTERN, today_eastern
from data.snapshot import take_snapshot
from data.storage import SnapshotStore, StoredSnapshot
from data.transactions import fetch_transactions
from data.valuation import value_at_close
from models.ips import load_policy
from models.portfolio import Account
from notify.discord_bot import Channel, DiscordNotifier, DiscordRestTransport
from notify.messages import (
    alerts_message,
    daily_close_message,
    error_message,
    login_needs_attention,
    login_status,
    online_message,
    snapshot_message,
)
from notify.redact import redact
from observability import runlog
from observability.runlog import read_events, start_run
from observability.summary import month_llm_spend, summarize_runs
from signals.portfolio_checks import Analysis, Finding, Severity, analyze


def _money(value: Decimal) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.2f}"


def _broker(settings: Settings, *, interactive: bool) -> SchwabReadOnlyBroker:
    return connect(
        settings.schwab_app_key,
        settings.schwab_app_secret,
        settings.schwab_token_path,
        settings.schwab_callback_url,
        parse_account_labels(settings.schwab_account_labels),
        interactive=interactive,
    )


def cmd_login(settings: Settings) -> int:
    token = settings.schwab_token_path
    token.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # New files (the token) are created owner-only from the first byte.
    os.umask(0o077)
    print("A Schwab login URL will be printed. Open it, log in and approve access.")
    print("Your browser then lands on a page that fails to load; that's expected.")
    print("Copy that page's full URL and paste it here.\n")
    broker = _broker(settings, interactive=True)
    os.chmod(token, 0o600)
    accounts = broker.get_accounts()
    print(f"\nLogged in. Token saved to {token} (owner-only permissions).")
    for a in accounts:
        print(f"  {a.alias:<14} {a.masked_number}  {a.kind.value}")
    unlabelled = [a for a in accounts if a.kind.value == "unknown"]
    if unlabelled:
        print("\nSome accounts have no label. Set SCHWAB_ACCOUNT_LABELS in .env.")
    return 0


def _print_account(a: Account) -> None:
    total = a.balances.liquidation_value
    print(f"\n{a.alias} ({a.kind.value}, {a.masked_number})  total {_money(total)}")
    print(f"  {'symbol':<8} {'qty':>10} {'value':>14} {'% acct':>7} {'cost':>14} {'gain/loss':>13}")
    for p in sorted(a.positions, key=lambda p: p.market_value, reverse=True):
        pct = (p.market_value / total * 100) if total else Decimal("0")
        print(
            f"  {p.symbol:<8} {p.quantity:>10,.3f} {_money(p.market_value):>14} {pct:>6.1f}%"
            f" {_money(p.cost_basis):>14} {_money(p.unrealized_pnl):>13}"
        )
    cash = a.balances.cash + a.balances.money_market
    cash_pct = (cash / total * 100) if total else Decimal("0")
    print(f"  {'cash':<8} {'':>10} {_money(cash):>14} {cash_pct:>6.1f}%")


def _ready_broker(settings: Settings) -> SchwabReadOnlyBroker | None:
    """A broker from the saved token, or None (with a message) if a login is needed."""
    token = settings.schwab_token_path
    if not token.exists():
        print("No Schwab token yet. Run: uv run python src/cli.py login")
        return None
    age = token_age_days(token)
    if age >= TOKEN_LIFETIME_DAYS:
        print(f"Schwab login expired ({age:.1f} days old). Run the login command again.")
        return None
    return _broker(settings, interactive=False)


def _login_age_note(settings: Settings) -> str:
    age = token_age_days(settings.schwab_token_path)
    return f"Schwab login is {age:.1f} days old; re-login needed after {TOKEN_LIFETIME_DAYS} days."


def cmd_holdings(settings: Settings) -> int:
    broker = _ready_broker(settings)
    if broker is None:
        return 1
    live = broker.get_accounts()
    held = {p.symbol for a in live for p in a.positions if p.asset_type != "OPTION"}
    accounts = value_at_close(live, broker.get_quotes(sorted(held)))
    for a in accounts:
        _print_account(a)
    grand = sum((a.balances.liquidation_value for a in accounts), Decimal("0"))
    live_total = sum((a.balances.liquidation_value for a in live), Decimal("0"))
    if grand == live_total:
        print(f"\nAll accounts: {_money(grand)}")
    else:  # after the close: after-hours trades move the live value, not the close
        print(f"\nAll accounts at the 4:00 PM close: {_money(grand)}")
        print(f"Live, including after-hours trades: {_money(live_total)}")
    print(_login_age_note(settings))
    print("\n(Expense ratios come in a later step. Decision support only, not financial advice.)")
    return 0


def _notifier(settings: Settings) -> DiscordNotifier:
    token, channels = settings.require_discord()
    return DiscordNotifier(
        DiscordRestTransport(token),
        {Channel(name): channel_id for name, channel_id in channels.items()},
    )


def _post_system(settings: Settings, text: str) -> None:
    asyncio.run(_notifier(settings).send(Channel.SYSTEM, text))


NO_LOGIN_MESSAGE = "⛔ No Schwab login yet. Run `login` on the server."


def cmd_snapshot(settings: Settings, *, force: bool, notify: bool, notify_success: bool) -> int:
    """Daily snapshot. ``notify`` posts problems only; ``notify_success`` posts every run."""
    notify = notify or notify_success
    broker = _ready_broker(settings)
    if broker is None:
        if notify and settings.schwab_token_path.exists():
            _post_system(settings, login_status(token_age_days(settings.schwab_token_path)))
        elif notify:
            _post_system(settings, NO_LOGIN_MESSAGE)
        return 1
    try:
        with SnapshotStore(settings.snapshot_db_path) as store:
            result = take_snapshot(broker, store, force=force)
    except Exception as exc:
        if notify:
            _post_system(settings, error_message("Daily snapshot", exc))
        raise
    if result.skipped:
        print(f"No snapshot for {result.market_date}: {result.skipped.value}.")
        print("Use --force to save one anyway.")
    else:
        print(
            f"Saved snapshot for {result.market_date}: {result.accounts} accounts, "
            f"{result.positions} positions -> {settings.snapshot_db_path}"
        )
    print(_login_age_note(settings))
    if notify_success:
        _post_system(settings, snapshot_message(result, token_age_days(settings.schwab_token_path)))
        print("Posted status to #system.")
    return 0


def cmd_login_check(settings: Settings, *, notify: bool) -> int:
    """Warn in #system when the Schwab login is due (day 6+), expired or missing."""
    token = settings.schwab_token_path
    if not token.exists():
        print(NO_LOGIN_MESSAGE)
        if notify:
            _post_system(settings, NO_LOGIN_MESSAGE)
        return 1
    age = token_age_days(token)
    status = login_status(age)
    print(status)
    if notify and login_needs_attention(age):
        _post_system(settings, status)
        print("Posted reminder to #system.")
    return 1 if age >= TOKEN_LIFETIME_DAYS else 0


def cmd_discord_test(settings: Settings, *, all_channels: bool) -> int:
    token = settings.schwab_token_path
    age = token_age_days(token) if token.exists() else None
    if not all_channels:
        _post_system(settings, online_message(datetime.now(EASTERN), age))
        print("Posted to #system. Check Discord.")
        return 0
    notifier = _notifier(settings)
    missing = 0
    for channel in Channel:
        try:
            asyncio.run(
                notifier.send(channel, f"🔧 Test message for #{channel.value.replace('_', '-')}")
            )
            print(f"  #{channel.value:<13} posted")
        except RuntimeError as exc:
            missing += 1
            print(f"  #{channel.value:<13} NOT posted: {exc}")
    print("Check each channel in Discord." if not missing else "Fix the channels above in .env.")
    return 1 if missing else 0


def _print_analysis(result: Analysis, coverage_min: Decimal) -> None:
    print(f"Portfolio check for {result.market_date}\n")
    print(f"  {'holding':<8} {'% total':>8}  kind")
    for w in result.weights:
        lev = f" ({w.leverage}x)" if w.leverage > 1 else ""
        print(f"  {w.symbol:<8} {w.pct_of_total:>7.1f}%  {w.kind}{lev}")
    print(f"  {'cash':<8} {result.cash_pct:>7.1f}%")
    if result.options_pct:
        print(
            f"  {'options':<8} {result.options_pct:>7.1f}%  (short options owed, if closed today)"
        )
    if result.short_options:
        print("\nShort options:")
        for o in result.short_options:
            itm = "ITM" if o.in_the_money else "OTM"
            tv = f"time value ${o.time_value:,.2f}" if o.time_value is not None else "no quote"
            print(
                f"  {o.account_alias:<12} {o.contracts} x {o.label}  {itm}, {tv}, "
                f"{o.days_to_expiry} days left"
            )
    for alias, pct in result.put_coverage_pct.items():
        status = "OK" if pct >= coverage_min else "BELOW POLICY"
        print(f"\nPut cash coverage, {alias}: {pct:.0f}% ({status})")
    for severity in (Severity.ALERT, Severity.WATCH, Severity.INFO):
        found = result.by_severity(severity)
        if found:
            print(f"\n{severity.value.upper()}:")
            for f in found:
                print(f"  - {f.message}")
    if not result.findings:
        print("\nNo findings. No action needed.")


def _new_alerts(store: SnapshotStore, result: Analysis, per_holding_limit: int) -> list[Finding]:
    fresh: list[Finding] = []
    seen: set[str] = set()
    for f in result.by_severity(Severity.ALERT):
        if f.key in seen or store.alert_sent(result.market_date, f.key):
            continue  # one alert per key per day (drop alerts share holding:<SYMBOL>)
        seen.add(f.key)
        fresh.append(f)
    return fresh if per_holding_limit > 0 else []


def cmd_analyze(settings: Settings, *, notify: bool) -> int:
    if not settings.snapshot_db_path.exists():
        print("No snapshots yet. Run: uv run python src/cli.py snapshot")
        return 1
    policy = load_policy(settings.ips_path)
    with SnapshotStore(settings.snapshot_db_path) as store:
        days = store.market_dates()
        if not days:
            print("No snapshots yet.")
            return 1
        current = store.load(days[-1])
        previous = store.load(days[-2]) if len(days) > 1 else None
        assert current is not None
        result = analyze(current, previous, policy, store.peak_total(current.market_date))
        _print_analysis(result, policy.options.min_put_cash_coverage_pct)
        if notify:
            fresh = _new_alerts(store, result, policy.alerts.max_alerts_per_holding_per_day)
            notifier = _notifier(settings)
            if fresh:
                asyncio.run(
                    notifier.send(Channel.ALERTS, alerts_message(result.market_date, fresh))
                )
                now = datetime.now(EASTERN)
                for f in fresh:
                    store.record_alert(result.market_date, f.key, now)
                print(f"\nPosted {len(fresh)} alert(s) to #alerts.")
            else:
                print("\nNo new alerts to post.")
            _post_daily_close(notifier, store, current, fresh)
    return 0


DAILY_CLOSE_KEY = "daily_close"


def _post_daily_close(
    notifier: DiscordNotifier,
    store: SnapshotStore,
    snapshot: StoredSnapshot,
    alerts: list[Finding],
    *,
    today: date | None = None,
) -> bool:
    """Post the close summary to #daily once per market day, for today's snapshot only."""
    if snapshot.market_date != (today or today_eastern()):
        print("No snapshot for today, so no #daily message.")
        return False
    if store.alert_sent(snapshot.market_date, DAILY_CLOSE_KEY):
        print("Today's #daily message was already posted.")
        return False
    try:
        asyncio.run(notifier.send(Channel.DAILY, daily_close_message(snapshot, alerts)))
    except RuntimeError as exc:
        if "no Discord channel configured" not in str(exc):
            raise
        print("Skipped the #daily message: set DISCORD_CHANNEL_DAILY in .env.")
        return False
    store.record_alert(snapshot.market_date, DAILY_CLOSE_KEY, datetime.now(EASTERN))
    print("Posted the close summary to #daily.")
    return True


def cmd_weekly_memo(settings: Settings, *, post: bool, use_ai: bool) -> int:
    if not settings.snapshot_db_path.exists():
        print("No snapshots yet. Run: uv run python src/cli.py snapshot")
        return 1
    policy = load_policy(settings.ips_path)
    with SnapshotStore(settings.snapshot_db_path) as store:
        facts = build_facts(store, policy, today_eastern())
    if facts is None:
        print("No snapshots this week; nothing to report.")
        if post:
            _post_system(settings, "🗓️ Weekly memo skipped: no snapshots this week.")
        return 0
    summary: MemoSummary | None = None
    reason: str | None = "AI turned off for this run" if not use_ai else None
    if use_ai:
        try:
            summary = summarize(facts)
            print(
                f"AI summary by {summary.model}: {summary.input_tokens} in / "
                f"{summary.output_tokens} out tokens, about ${summary.estimated_cost_usd:.3f}"
            )
        except MemoUnavailable as exc:
            reason = str(exc)
            print(f"AI summary unavailable: {reason}")
    memo = compose_memo(facts, summary, reason)
    print("\n" + memo)
    if post:
        with SnapshotStore(settings.snapshot_db_path) as store:
            memo_id = _post_weekly_memo(_notifier(settings), store, facts, summary, reason)
        print(f"\nPosted to #weekly-memo and saved as memo {memo_id}.")
        if use_ai and summary is None:
            _post_system(settings, f"⚠️ Weekly memo sent without AI summary: {reason}.")
    return 0


def _post_weekly_memo(
    notifier: DiscordNotifier,
    store: SnapshotStore,
    facts: MemoFacts,
    summary: MemoSummary | None,
    reason: str | None,
    *,
    now: datetime | None = None,
) -> int:
    """Post the memo, then save it to memo history. Only memos that were actually
    posted are saved, as the redacted text Discord received."""
    memo = compose_memo(facts, summary, reason)
    asyncio.run(notifier.send(Channel.WEEKLY_MEMO, memo))
    return store.save_memo(
        week_end=facts.week_end,
        posted_at=now or datetime.now(EASTERN),
        memo_text=redact(memo),
        facts_text=facts.text,
        summary_text=summary.text if summary else None,
        model=summary.model if summary else None,
        prompt_sha=SYSTEM_PROMPT_SHA if summary else None,
        input_tokens=summary.input_tokens if summary else None,
        output_tokens=summary.output_tokens if summary else None,
        cost_usd=summary.estimated_cost_usd if summary else None,
        fallback_reason=None if summary else reason,
        run_id=runlog.current().run_id,
    )


def cmd_memos(settings: Settings, *, show: int | None, week: str | None, limit: int) -> int:
    """List posted memos, or print one in full (terminal only)."""
    if not settings.snapshot_db_path.exists():
        print("No database yet; no memos have been posted.")
        return 1
    with SnapshotStore(settings.snapshot_db_path) as store:
        if show is not None or week is not None:
            m = (
                store.memo(show)
                if show is not None
                else store.latest_memo(date.fromisoformat(week or ""))
            )
            if m is None:
                print("No such memo.")
                return 1
            ai = (
                f"{m.model}, prompt {m.prompt_sha}, {m.input_tokens} in / {m.output_tokens} out"
                f" tokens, ${m.cost_usd:.3f}"
                if m.model
                else f"facts only ({m.fallback_reason or 'no AI'})"
            )
            posted = m.posted_at.astimezone(EASTERN)
            print(f"Memo {m.id}: week ending {m.week_end}, posted {posted:%Y-%m-%d %H:%M %Z}")
            print(f"AI: {ai}; run {m.run_id or '-'}\n")
            print(m.memo_text)
            return 0
        rows = store.memos(limit)
    if not rows:
        print("No memos posted yet. They're saved from the next weekly-memo --post.")
        return 0
    print(f"{'id':>4}  {'week end':<10}  {'posted':<16}  {'model':<18}  cost")
    for m in rows:
        cost = f"${m.cost_usd:.3f}" if m.cost_usd is not None else "-"
        print(
            f"{m.id:>4}  {m.week_end}  {m.posted_at:%Y-%m-%d %H:%M}  "
            f"{m.model or 'facts only':<18}  {cost}"
        )
    print("\nShow one: memos --show ID, or memos --week YYYY-MM-DD")
    return 0


def cmd_monthly_report(
    settings: Settings, *, post: bool, month: str | None, details: bool = False
) -> int:
    broker = _ready_broker(settings)
    if broker is None:
        if post:
            _post_system(settings, "⛔ Monthly report skipped: Schwab login needed.")
        return 1
    policy = load_policy(settings.ips_path)
    today = today_eastern()
    if month:
        year, mon = (int(x) for x in month.split("-"))
        start, end = month_bounds(year, mon)
    else:
        start, end = previous_month(today)
    accounts = broker.get_accounts()
    kinds = {a.alias: a.kind.value for a in accounts}
    history_start = datetime(end.year - 1, 1, 1, tzinfo=EASTERN)
    transactions = fetch_transactions(broker, kinds, history_start, datetime.now(EASTERN))
    deposits = classify_deposits(transactions, kinds, load_adjustments(settings.contributions_path))
    status = contribution_status(deposits, policy.contributions, as_of=today)
    store = SnapshotStore(settings.snapshot_db_path) if settings.snapshot_db_path.exists() else None
    try:
        report = compose_monthly_report(status, store, policy, start, end)
    finally:
        if store is not None:
            store.close()
    print(report)
    if details:
        print("\nIRA inflows found (date | account | Schwab type | tax year | how | description):")
        for d in deposits:
            if d.account_kind in ("roth_ira", "traditional_ira"):
                print(
                    f"  {d.day} | {d.account_alias} | {d.schwab_type} | {d.tax_year} | "
                    f"{d.source} | {d.description or ''} | {_money(d.amount)}"
                )
    if post:
        notifier = _notifier(settings)
        asyncio.run(notifier.send(Channel.MONTHLY_PLAN, report))
        print("\nPosted to #monthly-plan.")
        excess = [n for n in status.notes if n.startswith("⛔")]
        if excess:
            asyncio.run(notifier.send(Channel.ALERTS, "\n".join(excess)))
            print("Posted the excess-contribution warning to #alerts.")
    return 0


def cmd_runs(settings: Settings, *, limit: int) -> int:
    events = read_events(settings.run_log_path)
    if not events:
        print(f"No runs logged yet ({settings.run_log_path}).")
        return 0
    print(f"{'started (UTC)':<20} {'command':<15} {'status':<9} {'secs':>6} {'AI $':>7}  calls")
    for r in summarize_runs(events)[:limit]:
        secs = f"{r.duration_ms / 1000:.1f}" if r.duration_ms is not None else "-"
        calls = ", ".join(f"{k.removesuffix('_call').removesuffix('_post')} {n}"
                          for k, n in sorted(r.counts.items()))  # fmt: skip
        line = (
            f"{r.started[:19].replace('T', ' '):<20} {r.command:<15} {r.status:<9} "
            f"{secs:>6} {r.llm_cost_usd:>7.3f}  {calls}"
        )
        print(line + (f"  ⚠ {'; '.join(r.errors)}" if r.errors else ""))
    spend, n = month_llm_spend(events, datetime.now(UTC))
    print(f"\nAI spend this month: ${spend:.3f} across {n} call(s). Log: {settings.run_log_path}")
    return 0


def cmd_snapshots(settings: Settings) -> int:
    if not settings.snapshot_db_path.exists():
        print("No snapshots yet. Run: uv run python src/cli.py snapshot")
        return 0
    with SnapshotStore(settings.snapshot_db_path) as store:
        days = store.market_dates()
        print(f"{len(days)} snapshot(s) in {settings.snapshot_db_path}")
        for day in days[-10:]:
            snap = store.load(day)
            assert snap is not None
            positions = sum(len(a.positions) for a in snap.accounts)
            print(
                f"  {day}  {_money(snap.total_value):>14}  "
                f"{len(snap.accounts)} accounts, {positions} positions"
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="portfolio-copilot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login", help="log in to Schwab (manual flow); repeat every 7 days")
    sub.add_parser("holdings", help="show what you own and what it cost")
    snap = sub.add_parser("snapshot", help="save today's accounts after the market close")
    snap.add_argument(
        "--force", action="store_true", help="snapshot even if closed or before the close"
    )
    snap.add_argument("--notify", action="store_true", help="post to #system only on problems")
    snap.add_argument("--notify-success", action="store_true", help="post to #system on every run")
    check = sub.add_parser("login-check", help="remind in #system when the login is due")
    check.add_argument("--notify", action="store_true", help="post the reminder to #system")
    dtest = sub.add_parser("discord-test", help="post an 'online' message to #system")
    dtest.add_argument("--all", action="store_true", help="post a test to every channel")
    sub.add_parser("snapshots", help="list saved snapshots")
    monthly = sub.add_parser("monthly-report", help="Roth room, deposits and the month's review")
    monthly.add_argument("--post", action="store_true", help="post it to #monthly-plan")
    monthly.add_argument("--month", help="YYYY-MM (default: last month)")
    monthly.add_argument(
        "--details", action="store_true", help="list every counted IRA deposit (for checking)"
    )
    memo = sub.add_parser("weekly-memo", help="write the weekly memo (Claude summary + facts)")
    memo.add_argument("--post", action="store_true", help="post it to #weekly-memo")
    memo.add_argument("--no-ai", action="store_true", help="facts only; no API call")
    memos = sub.add_parser("memos", help="list posted weekly memos, or show one in full")
    memos.add_argument("--show", type=int, metavar="ID", help="print memo ID in full")
    memos.add_argument("--week", metavar="YYYY-MM-DD", help="print the latest memo for a week")
    memos.add_argument("-n", type=int, default=20, help="how many memos to list")
    an = sub.add_parser("analyze", help="check the latest snapshot against your policy")
    an.add_argument(
        "--notify",
        action="store_true",
        help="post new alerts to #alerts and the close summary to #daily",
    )
    runs = sub.add_parser("runs", help="recent runs and this month's AI spend (from the run log)")
    runs.add_argument("-n", type=int, default=15, help="how many runs to show")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.command == "runs":
        return cmd_runs(settings, limit=args.n)
    # Every other command is a logged run: one run ID ties its Schwab, Claude and Discord calls.
    details = {k: v for k, v in vars(args).items() if k != "command" and v not in (None, False)}
    with start_run(settings.run_log_path, args.command, **details) as run:
        run.exit_code = _dispatch(args, settings)
    return run.exit_code


def _dispatch(args: argparse.Namespace, settings: Settings) -> int:
    if args.command == "login":
        return cmd_login(settings)
    if args.command == "snapshot":
        return cmd_snapshot(
            settings, force=args.force, notify=args.notify, notify_success=args.notify_success
        )
    if args.command == "login-check":
        return cmd_login_check(settings, notify=args.notify)
    if args.command == "discord-test":
        return cmd_discord_test(settings, all_channels=args.all)
    if args.command == "monthly-report":
        return cmd_monthly_report(settings, post=args.post, month=args.month, details=args.details)
    if args.command == "weekly-memo":
        return cmd_weekly_memo(settings, post=args.post, use_ai=not args.no_ai)
    if args.command == "memos":
        return cmd_memos(settings, show=args.show, week=args.week, limit=args.n)
    if args.command == "analyze":
        return cmd_analyze(settings, notify=args.notify)
    if args.command == "snapshots":
        return cmd_snapshots(settings)
    return cmd_holdings(settings)


if __name__ == "__main__":
    sys.exit(main())
