# Portfolio Copilot — Project Rules

## What this project is
An open-source, multi-agent portfolio copilot for long-term investors with a
Schwab brokerage account. It reads account data, market data and news, runs
analysis with specialist AI agents, and sends recommendations to a private
Discord server. The owner places trades manually. The repo is PUBLIC.

Personal context lives outside git:
- @private/PROFILE.md — the owner's investor profile and current status
- `private/GUIDE.md` — how the system works, where things stand, and the
  roadmap (read it when you need that context)
Both are gitignored. If they are missing (e.g. a fresh public clone), work
from this file alone and never ask for or invent personal details.

## Public repo rules (never break these)
1. **Nothing personal is ever committed.** No account numbers or hashes,
   balances, positions, transactions, contribution amounts, names, emails,
   or anything from `private/`. Code and docs must read as generic software
   for "the owner", never describe the real owner.
2. **No secrets in code, git, logs, prompts, or Discord messages.** Secrets
   live only in `.env` (chmod 600, gitignored), loaded from environment
   variables. Ship a `.env.example` with placeholder names only.
3. **Never commit runtime data:** `*.db`, token files, logs, exports,
   screenshots of real accounts. Check `.gitignore` covers anything new.
4. **Fixtures are synthetic.** Tests use made-up accounts and positions shaped
   like real API responses. Never record and commit live responses.
5. **Before every commit:** run the secret scanner (gitleaks via pre-commit)
   and `git diff --staged` for anything personal. If in doubt, leave it out.
6. Mask account numbers to the last 4 digits in all runtime output.

## Trading capability: read-only now, built to allow order staging later
Current phase: **READ-ONLY.**

1. **No code that places, replaces or cancels orders** exists in this phase:
   no imports of schwab-py order helpers/builders/templates, no POST/PUT/DELETE
   to `/orders`. Not behind a flag, not "for later".
2. **All read access goes through `src/broker/schwab_readonly.py`.** No other
   module imports `schwab` (schwab-py). It exposes only: accounts/balances,
   positions, transactions, quotes, price history, instruments, market hours.
3. **Leave room for orders, as data only.** Agents may output structured
   `OrderProposal` objects (`src/models/order_proposal.py`): account alias,
   symbol, side, quantity or dollar amount, order type (limit by default),
   limit price, time in force, rationale, risk, confidence. In this phase a
   proposal is only formatted into a Discord message for the owner to enter
   by hand in the Schwab app. Store every proposal for scoring.
   **Option proposals** (approved by the owner) use the same model with
   option fields: put/call, strike, expiration, contracts, open/close. Only
   two strategies are valid: sell-to-open cash-secured puts (cash covering
   full assignment must be shown) and sell-to-open covered calls (100 shares
   per contract must be shown), plus buy-to-close of those positions. A roll
   is a linked close + open pair. Maximum expiration comes from the IPS.
   Never: buying options to open, spreads, naked calls, margin, short stock.
   Option proposals are manual-entry only, in every phase.
4. **Future order-staging phase (do not build until the owner explicitly asks
   in chat and updates this section):**
   - Separate module `src/broker/schwab_orders.py`; the read-only path never
     imports it. Disabled unless `ORDERS_ENABLED=true`.
   - Human approval per order: the owner approves one specific proposal in
     Discord; nothing is sent without that approval. No auto-trading.
   - Guardrails in code: limit orders only, per-order and daily dollar caps,
     symbol allowlist, no options/margin/short selling, dry-run mode, and an
     append-only audit log. Option proposals are never staged; the owner
     enters them by hand.
   - Note: Schwab's API has no "suggested/pending for approval" order that
     appears in the Schwab app. An order sent through the API is a live order,
     so the approval step must happen before sending.
5. Design the broker layer behind a small `Broker` interface so other brokers
   could be added later.

## Recommendation standards
- Built for long-term investing: "no action" is a normal, valid output; bias
  against trading. Large drops are framed as context or possible buying
  opportunities per the investor's policy, never as panic-sell signals.
- Every recommendation states what to do, why, the main risk, and what would
  change the view, in plain language.
- Account-aware: consider Roth vs taxable placement, and in taxable accounts
  holding periods and wash sales across ALL linked accounts.
- The Investment Policy Statement is the source of truth for targets and
  limits: `config/ips.example.yaml` is committed (generic example);
  `private/ips.yaml` is the real one, gitignored.
- Decision support only, not financial advice. Say so in the README.

## Tech stack
- Python (managed with `uv`), schwab-py, SQLite, systemd user timers.
- Claude API (`anthropic` SDK): used only where language matters (today, the
  weekly memo). Cheap/fast model for triage, stronger model for memos and real
  alerts. Keep running costs low.
- discord.py for messages (follow-up Q&A planned).
- News (planned): SEC EDGAR + a free-tier news API.
- `pandas_market_calendars` for US market days/hours; schedule in
  America/New_York.
- Network: no inbound ports. Schwab OAuth callback `https://127.0.0.1:8182`,
  completed by pasting the redirect URL (schwab-py manual flow).

## Layout (target)
```
src/
  broker/base.py              # Broker interface
  broker/schwab_readonly.py   # the ONLY Schwab access point (this phase)
  models/order_proposal.py    # proposals as data, never sent
  data/                       # snapshots, storage (SQLite)
  signals/                    # pure-Python calculations, no LLM
  agents/                     # portfolio, contributions, tax, news, market, orchestrator
  notify/discord_bot.py
  scheduler.py
config/                       # committed examples only
private/                      # gitignored: PROFILE.md, GUIDE.md, ips.yaml, data
tests/fixtures/               # synthetic data only
```

## Testing
- Tests run on synthetic fixtures, never a live account.
- Keep a test that fails if any module other than the read-only wrapper
  imports `schwab`, or if order-placement names appear in `src/` while
  `ORDERS_ENABLED` support has not been approved.

## Portfolio quality (this repo is a showcase)
- Clear README: what it does, architecture diagram, setup with placeholders,
  safety design (read-only, approval-gated orders), disclaimer.
- Type hints, small modules, tests, CI (lint + tests + secret scan).
- Meaningful commit messages; no generated junk committed.
