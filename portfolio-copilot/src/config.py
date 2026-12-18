"""Settings loaded from environment variables (populated from ``.env``).

Secrets are read here and passed to the code that needs them. They are never
logged; ``Settings.__repr__`` hides them.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing required environment variable {name}")
    return value


@dataclass(frozen=True)
class Settings:
    schwab_app_key: str = field(repr=False)
    schwab_app_secret: str = field(repr=False)
    schwab_callback_url: str
    schwab_token_path: Path
    schwab_account_labels: str
    snapshot_db_path: Path
    orders_enabled: bool
    ips_path: Path = Path("private/ips.yaml")
    contributions_path: Path = Path("private/contributions.yaml")
    run_log_path: Path = Path("private/logs/runs.jsonl")
    discord_bot_token: str = field(default="", repr=False)
    discord_channels: dict[str, int] = field(default_factory=dict)

    def require_discord(self) -> tuple[str, dict[str, int]]:
        if not self.discord_bot_token:
            raise RuntimeError("missing required environment variable DISCORD_BOT_TOKEN")
        if not self.discord_channels:
            raise RuntimeError("no DISCORD_CHANNEL_* ids set in .env")
        return self.discord_bot_token, self.discord_channels

    @classmethod
    def from_env(cls, env_file: str | os.PathLike[str] | None = ".env") -> Settings:
        if env_file is not None:
            load_dotenv(env_file, override=False)
        orders_enabled = os.environ.get("ORDERS_ENABLED", "false").strip().lower() == "true"
        if orders_enabled:
            # Order staging is not built in this phase; refuse to pretend otherwise.
            raise RuntimeError("ORDERS_ENABLED=true is not supported in the read-only phase")
        return cls(
            schwab_app_key=_require("SCHWAB_APP_KEY"),
            schwab_app_secret=_require("SCHWAB_APP_SECRET"),
            schwab_callback_url=os.environ.get("SCHWAB_CALLBACK_URL", "https://127.0.0.1:8182"),
            schwab_token_path=Path(os.environ.get("SCHWAB_TOKEN_PATH", "private/tokens.json")),
            schwab_account_labels=os.environ.get("SCHWAB_ACCOUNT_LABELS", ""),
            snapshot_db_path=Path(os.environ.get("SNAPSHOT_DB_PATH", "private/portfolio.db")),
            orders_enabled=False,
            ips_path=Path(os.environ.get("IPS_PATH", "private/ips.yaml")),
            contributions_path=Path(
                os.environ.get("CONTRIBUTIONS_PATH", "private/contributions.yaml")
            ),
            run_log_path=Path(os.environ.get("RUN_LOG_PATH", "private/logs/runs.jsonl")),
            discord_bot_token=os.environ.get("DISCORD_BOT_TOKEN", "").strip(),
            discord_channels=_discord_channels(),
        )


DISCORD_CHANNEL_VARS = {
    "alerts": "DISCORD_CHANNEL_ALERTS",
    "daily": "DISCORD_CHANNEL_DAILY",
    "weekly_memo": "DISCORD_CHANNEL_WEEKLY_MEMO",
    "monthly_plan": "DISCORD_CHANNEL_MONTHLY_PLAN",
    "system": "DISCORD_CHANNEL_SYSTEM",
}


def _discord_channels() -> dict[str, int]:
    channels: dict[str, int] = {}
    for name, var in DISCORD_CHANNEL_VARS.items():
        raw = os.environ.get(var, "").strip()
        if not raw:
            continue
        if not raw.isdigit():
            raise RuntimeError(f"{var} must be a numeric Discord channel id")
        channels[name] = int(raw)
    return channels
