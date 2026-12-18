# Personal Projects — Repo Rules

This repo holds several small projects, one per folder. Each folder may have
its own CLAUDE.md with project-specific rules; those apply inside that folder
in addition to these. The repo is PUBLIC.

## Keep docs current with every commit
Before each commit, update every document the change affects, in the same
commit, so nothing goes out of date:
- the project's `README.md` (what it does, status, usage, setup), and the
  root `README.md` if the project list or a summary changes;
- the project's `CHANGELOG.md`, where there is one;
- guides in `docs/` and the project's `CLAUDE.md` when facts in them change
  (commands, schedules, channels, settings, layout, tech stack);
- `.env.example` and committed config examples when a setting is added,
  renamed or removed;
- git-ignored private notes (such as guides in `private/`): keep them
  current too, but never commit them.

When committing, say which documents were updated, or that none needed it.

## Privacy (all projects)
- Nothing personal is committed: no names of my banks, employer, accounts,
  balances, transactions, or real data. Use generic examples in code, tests
  and docs; keep real values in git-ignored local config files.
- No secrets in code, git, logs or messages. Secrets live only in git-ignored
  files (`.env` and similar), owner-only where possible.
- Planning and handoff notes that name real people, banks or servers stay
  out of git (git-ignored or in a `private/` folder).
