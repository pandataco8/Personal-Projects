# Changelog

Notes for picking up where the last session left off. Newest first.

## Unreleased

### Added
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

### Roadmap status (see the private handoff)
- Phase 1.1 logging and observability: done (this entry).
- Phase 1.2 policy as code: rule checks are already deterministic Python with
  tests; Claude only summarizes. Allocation-band and cash-target checks are not
  built (the current IPS sets no targets).
- Phase 1.3 evals: not started.
- Phase 1.4 caching / skip unchanged LLM calls: not started.

## 2026-12-14
- Portfolio Copilot added to the Personal-Projects repo (PR #1): read-only
  Schwab wrapper, daily snapshots, policy checks, weekly memo, monthly
  contribution report, systemd deployment, 209 tests.
