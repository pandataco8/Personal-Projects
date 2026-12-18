# Personal Projects

Small projects I built with [Claude Code](https://claude.com/claude-code). Each folder runs on its own.

| Project | What it is | Stack |
|---|---|---|
| [portfolio-copilot](portfolio-copilot/) | Read-only portfolio copilot for a long-term investor: daily Schwab snapshots, policy checks on holdings and options, a daily close summary, a Claude-written weekly memo and a monthly contribution report, delivered to Discord | Python, schwab-py, SQLite, Claude API, discord.py, systemd |
| [money-tracker](money-tracker/) | Web app for tracking side-job income through a payment pipeline against spending: am I earning more than I spend? | HTML, CSS, JavaScript, Node test runner |

## Run them

Requirements: Node 18+ (and Python 3 for `npm start`, which uses its built-in web server) for money-tracker; Python 3.12+ and [uv](https://docs.astral.sh/uv/) for portfolio-copilot.

### money-tracker

```bash
cd money-tracker
npm test           # no installs needed
npm start          # open http://localhost:8000
```

### portfolio-copilot

```bash
cd portfolio-copilot
uv sync --all-groups
uv run pytest      # synthetic data only, no account needed
```

See [portfolio-copilot/README.md](portfolio-copilot/README.md) for setup, the safety design and deployment.
