# Portfolio Copilot

A read-only portfolio copilot for long-term investors with a Charles Schwab
brokerage account. Every trading day it saves a snapshot of the owner's
accounts, checks it against a written Investment Policy Statement, and reports
to a private Discord server: a daily close summary, alerts when a rule is
triggered, a Claude-written weekly memo and a monthly contribution report.
**The owner places every trade by hand.**

> **Disclaimer:** This project is decision support, not financial advice. It
> can be wrong. Nothing here is a recommendation to buy or sell any security.

## Status

Running daily on an always-on server: read-only Schwab access, daily snapshots
in SQLite, policy checks (holdings, options, drops), the daily close summary
and alerts, the weekly memo (the one LLM step), the monthly contribution
report, login reminders and a structured run log with AI cost tracking.

The weekly memo has an eval suite: 16 synthetic weeks scored by three code
checks and an LLM judge. Fixing what it found raised the pass rate from 69%
(22/32, two runs) to 100% (16/16); see
[evals/weekly_memo/RESULTS.md](evals/weekly_memo/RESULTS.md). Posted memos are kept
in a memo history. Planned: answering questions in Discord with a tool-use
loop, and more specialist agents (tax, news).

## Architecture

```
            ┌──────────────── read-only ────────────────┐
Schwab API ─┤ broker/schwab_readonly.py  (only schwab   │
            │ import; accounts, positions, txns, quotes,│
            │ history, instruments, market hours)       │
            └───────────────┬───────────────────────────┘
                            │ broker-neutral models (models/)
                            ▼
              data/ (SQLite snapshots) ──► signals/ (policy checks, pure Python)
                            │                         │
                            ▼                         ▼
     agents/ weekly memo (one Claude call), monthly report, contribution planner
                            │
                            │   OrderProposal (data only, never sent)
                            ▼
     notify/ (redaction filter) ──► Discord: #daily #alerts #weekly-memo
                                             #monthly-plan #system

     observability/ logs every run: Schwab calls, the Claude call, cost, Discord posts
     systemd user timers run each command on the US market schedule
```

Almost everything is plain, tested Python. Claude is used only where language
matters (writing the weekly memo) and never decides whether a rule is broken.

## Safety design

- **Read-only by construction.** No code that places, replaces or cancels
  orders exists. Only `src/broker/schwab_readonly.py` may import `schwab-py`,
  and it exposes reads only. `tests/test_safety.py` fails the build if any
  other module imports `schwab` or if order-placement names appear in `src/`.
- **Proposals are data.** Agents emit `OrderProposal` objects (limit orders by
  default) that are formatted as a message for the owner to enter manually.
- **Future order staging** (not built) would live in a separate module, be off
  unless `ORDERS_ENABLED=true`, require per-order human approval, and enforce
  limit-only orders, dollar caps, a symbol allowlist and an audit log. Today
  `ORDERS_ENABLED=true` is refused at startup.
- **No secrets in git.** Secrets live only in `.env` (chmod 600). gitleaks runs
  in pre-commit and CI. Test fixtures are synthetic.
- **Masking.** Account numbers are shown only as `****1234`; Schwab account
  hashes never leave the wrapper.
- **No inbound ports.** Schwab OAuth uses the manual flow: approve in a
  browser, paste the redirect URL back.

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/pandataco8/Personal-Projects.git
cd Personal-Projects/portfolio-copilot
uv sync --all-groups
uv run pre-commit install                 # hooks are defined at the repo root
cp .env.example .env && chmod 600 .env   # then fill in your own values
uv run pytest
```

1. Create an app at developer.schwab.com with *Accounts and Trading
   Production* and *Market Data Production*, callback
   `https://127.0.0.1:8182`. Wait until its status is **Ready For Use**.
2. Put the app key and secret in `.env`, and label your accounts by the last
   three digits of each account number in `SCHWAB_ACCOUNT_LABELS` (Schwab's API does not say which
   account is a Roth IRA).
3. Schwab refresh tokens expire after 7 days, so the login is repeated weekly.

## Usage

```bash
uv run python src/cli.py login      # Schwab login (manual flow); repeat every 7 days
uv run python src/cli.py holdings   # what you own, cost basis, gain/loss, cash
uv run python src/cli.py snapshot   # save today's accounts after the close (skips holidays)
uv run python src/cli.py snapshots  # list saved snapshots
uv run python src/cli.py snapshot --notify  # post to #system only if something is wrong
uv run python src/cli.py login-check --notify  # remind in #system from day 6 of the login
uv run python src/cli.py discord-test       # post "online" to #system
uv run python src/cli.py analyze            # check the latest snapshot against your IPS
uv run python src/cli.py analyze --notify   # post new alerts to #alerts and the close summary to #daily
uv run python src/cli.py weekly-memo        # preview the weekly memo (--post to send, --no-ai for facts only)
uv run python src/cli.py memos              # posted memos; --show ID or --week YYYY-MM-DD for one in full
uv run python src/cli.py monthly-report     # Roth room, deposits, next deposit (--post to send)
uv run python src/cli.py runs               # recent runs and this month's AI spend
```

The analyzer (`src/signals/`, plain Python, no LLM) checks each snapshot
against the Investment Policy Statement: holding weights, short-option cash
coverage, covered calls, expirations, early-assignment risk, assignments, and
price drops. Drops are framed as context, never as sell signals. Lasting
conditions alert once when they start, and each alert is sent at most once
per day.

The weekly memo (`src/agents/`) is the first LLM step: plain Python builds
the week's facts (percentages and per-share figures only, never balances or
account numbers), and one Claude call turns them into a short plain-language
note. If the API call fails or is declined, the memo is still sent with the
facts alone and `#system` is told why.

Every memo that is posted is saved to memo history (a `memos` table in the
same SQLite database, append-only): the text as posted, the exact facts the
model was given, the model, prompt version, tokens, cost and run ID. Previews
aren't saved. `memos` lists them and shows one in full.

The monthly report (plain Python, no LLM) reads deposits from the
transaction history and tracks Roth IRA contributions per tax year against
the IPS limit, including January-April deposits designated for the previous
year (Schwab labels, or manual corrections in `private/contributions.yaml`;
see `config/contributions.example.yaml`). Going over the limit raises an alert.

Every command is logged as a *run* in `private/logs/runs.jsonl` (JSON Lines,
owner-only, kept 90 days): each Schwab call (endpoint, latency, status; never
the data), the Claude call (model, input facts, output text, tokens, cost,
latency) and each Discord post (channel and size; never the text), tied
together by a run ID. `runs` summarizes recent runs and this month's AI spend.

`#system` status messages never include balances or holdings. The daily
close summary in `#daily` is the one routine message with account values
(masked account numbers, the day's change from the broker's per-position day
P&L). Every outgoing
message is passed through a redaction filter (long digit runs masked to the
last 4, token- and key-shaped strings removed), and mentions are disabled so
the bot cannot ping anyone.

Snapshots go to a local SQLite database (`SNAPSHOT_DB_PATH`, default
`private/portfolio.db`), created owner-only, holding masked account numbers
only. A snapshot describes the **4:00 PM close**: the broker's live values keep
moving with after-hours trades until 8 PM, so each stock and ETF is re-valued at
its regular-session closing price, and the account total and day's change are
corrected by the same difference (`src/data/valuation.py`). Options, cash and
money market funds are kept as reported. Daily moves and drop alerts use the
regular-session change too. After the close, `holdings` shows both the
close-based total and the live after-hours one. One snapshot is kept per trading day; re-running the same day replaces it. The schema is
versioned; opening an older database upgrades it in place (version 1 → 2 adds
the memos table and keeps every snapshot), and an unknown version is refused.

To run it on an always-on Ubuntu server with systemd timers, see
[docs/DEPLOY.md](docs/DEPLOY.md).

## Development

```bash
uv run pytest          # tests on synthetic fixtures only
uv run ruff check .    # lint
uv run mypy            # types
```

The weekly memo eval (`evals/weekly_memo/`) calls the Claude API, so it costs a
little (about $0.30 for all 16 cases) and needs `ANTHROPIC_API_KEY`:

```bash
uv run python evals/weekly_memo/run.py --approve-harness --selftest  # judge must fail bad memos
uv run python evals/weekly_memo/run.py                               # all 16 cases
uv run python evals/weekly_memo/run.py --variant v2                  # a new variant
uv run python evals/weekly_memo/run.py --variant v2 --regrade        # re-score saved memos
```

The self-test checks the judge from both sides: a known-good memo must pass and
four known-bad memos must fail. `--regrade` re-scores a variant's saved memos with
the current graders (judge calls only), so runs can be compared under one judge.

The runner refuses to score if the eval or memo code changed since the last
`--approve-harness`. Results are written per variant under `evals/weekly_memo/`
and are not committed; the summary lives in `RESULTS.md`.

Personal configuration (investment policy, profile, plans) lives in a
gitignored `private/` directory. `config/ips.example.yaml` shows the
shape of an Investment Policy Statement with generic values.

## License

All rights reserved; see [LICENSE](LICENSE). The code is public for viewing
and evaluation only, and is provided as is, without warranty.
