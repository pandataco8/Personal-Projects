# Changelog

Notes for picking up where the last session left off. Newest first.

## Unreleased

### Fixed
- **Daily values now describe the 4:00 PM close.** The snapshot runs at 4:20 PM,
  during after-hours trading, and Schwab's live values and quote fields include
  after-hours trades, so `#daily` totals moved from one run to the next and didn't
  match the broker's end-of-day figures. Quotes now use Schwab's regular-session
  fields (`regularMarketLastPrice`, `regularMarketPercentChange`), and each stock
  and ETF is re-valued at that closing price, correcting the account total and
  day's change. Options, cash and money market funds are unchanged. This also
  makes drop alerts and weekly moves use the close. Snapshots saved before
  2026-12-23 keep their 4:20 PM values. `holdings` shows the close-based and
  live totals after the close.

### Added
- **Memo history.** Every weekly memo that is posted is saved to a new `memos`
  table in the snapshot database (append-only): the text as posted (redacted),
  the exact facts given to the model, model, prompt hash, tokens, cost, the
  reason if the AI part was missing, and the run ID. Previews and failed posts
  aren't saved. New `memos` command lists them (`--show ID`, `--week DATE`).
  Schema version 2; version-1 databases upgrade in place and keep their
  snapshots.
- **Weekly memo eval.** 16 synthetic weeks (`evals/weekly_memo/`), graded by three
  code checks (layout, every figure grounded in the facts, every alert covered)
  and a Claude Haiku judge (never sell into a drop, no lecturing, action fits the
  week); a memo passes only if all six pass. Includes a judge self-test on
  known-bad memos and a harness gate that refuses to score changed code until it's
  re-approved. About $0.27 per full run; results and failure review in
  `evals/weekly_memo/RESULTS.md`.
- **Stricter alert grader.** An alert counts as covered only when one memo line
  names its subject and its topic (for example "Individual" and "cash-secured"),
  not just the name; an alert type without a topic rule fails.

- **Eval: `--regrade` and a judge oracle.** `run.py --regrade` re-scores a
  variant's saved memos with the current graders, calling only the judge. The
  self-test now also requires a known-good event memo to pass, and prints the
  judge's reason for any wrong verdict.

### Changed
- **Weekly memo fixes from the eval.** Each option's distance to its strike ($ and %)
  is now computed in the memo facts, and the prompt forbids new numbers, requires
  the bottom line to name any alert, and drops optional trades unless a fact calls
  for one. Eval pass rate 69% (22/32, two runs) → 100% (16/16), same judge.
- **Eval judge rubric.** `action_fit` now says outright that "no action needed" and
  buying-opportunity framing are not suggested actions. The judge's pass rate on a
  known-good memo went from 3/5 to 5/5 self-tests.

### Fixed
- **Repeated alerts in the weekly memo.** A condition that alerted on several
  days (such as low put coverage) was listed once per day in the memo's facts;
  it's now listed once with "(on N days)". Found while building the eval.
- **Daily close summary in #daily.** After each trading day's snapshot,
  `analyze --notify` posts the total and per-account value (masked account
  numbers) and the day's change, taken from Schwab's per-position day P&L so
  deposits and sweeps don't count as gains. Triggered rules are listed as
  🚨 URGENT in the summary and still posted separately to #alerts, whose
  header is now also marked urgent. Posted once per market day; skipped with
  a note if `DISCORD_CHANNEL_DAILY` isn't set.
- **Run log (observability).** Every command is a logged run with a run ID.
  Events go to `private/logs/runs.jsonl` (JSON Lines, owner-only, 90-day
  retention): Schwab calls (endpoint, latency, HTTP status; never response
  data), the Claude memo call (model, full input facts and output text, tokens,
  cost, latency, stop reason, request ID, system prompt hash), Discord posts
  (channel, parts, size; never the text) and run start/end (status, duration,
  total AI cost). New `runs` command lists recent runs and month-to-date AI
  spend. Error messages are redacted like Discord messages.

## 2026-12-14
- Portfolio Copilot added to the Personal-Projects repo (PR #1): read-only
  Schwab wrapper, daily snapshots, policy checks, weekly memo, monthly
  contribution report, systemd deployment, 209 tests.
