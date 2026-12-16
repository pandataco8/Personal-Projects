"""Structured run log: one JSON object per line (JSON Lines), one run ID per command.

Every command (snapshot, analyze, weekly memo, ...) is a *run*. Everything the run
does that touches the outside world is an *event* in the same file, tied together
by the run ID (a "correlation ID"):

    {"ts": "...", "run_id": "a1b2c3d4e5f6", "kind": "schwab_call", "endpoint": "get_accounts",
     "latency_ms": 412.3, "status": "ok", "http_status": 200}

Code that wants to log calls ``current()``; outside a run that returns a no-op
logger, so library code and tests work without any setup.

What is never logged: secrets, account numbers, broker response bodies (balances).
Error messages pass through the same redaction filter as Discord messages.
The file lives in the git-ignored ``private/`` folder, owner-only, and lines older
than the retention period are pruned when a run starts.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from notify.redact import redact

RETENTION_DAYS = 90


def _now() -> datetime:
    return datetime.now(UTC)


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


class RunLog:
    """Writes events for one run. Use ``start_run`` rather than creating it directly."""

    def __init__(self, path: Path, command: str) -> None:
        self.path = path
        self.command = command
        self.run_id = uuid.uuid4().hex[:12]
        self.started = time.perf_counter()
        self.llm_cost_usd = Decimal(0)
        self.exit_code: int | None = None  # set by the caller; non-zero marks the run "failed"

    def event(self, kind: str, **fields: Any) -> None:
        record = {"ts": _now().isoformat(), "run_id": self.run_id, "kind": kind, **fields}
        line = json.dumps(record, default=_json_default, ensure_ascii=False)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    @contextmanager
    def timed(self, kind: str, **fields: Any) -> Iterator[dict[str, Any]]:
        """Log an event with its latency and ok/error status. Add fields via the yielded dict."""
        extra: dict[str, Any] = {}
        start = time.perf_counter()
        try:
            yield extra
        except Exception as exc:
            self.event(
                kind,
                **fields,
                **extra,
                latency_ms=round((time.perf_counter() - start) * 1000, 1),
                status="error",
                error_type=type(exc).__name__,
                error=redact(str(exc))[:300],
            )
            raise
        self.event(
            kind,
            **fields,
            **extra,
            latency_ms=round((time.perf_counter() - start) * 1000, 1),
            status="ok",
        )

    def add_llm_cost(self, cost_usd: Decimal) -> None:
        self.llm_cost_usd += cost_usd


class _NullRunLog(RunLog):
    """Used outside a run: accepts events and drops them."""

    def __init__(self) -> None:
        self.path = Path(os.devnull)
        self.command = ""
        self.run_id = ""
        self.started = time.perf_counter()
        self.llm_cost_usd = Decimal(0)
        self.exit_code = None

    def event(self, kind: str, **fields: Any) -> None:
        return None


_NULL = _NullRunLog()
_current: ContextVar[RunLog] = ContextVar("current_run_log", default=_NULL)


def current() -> RunLog:
    return _current.get()


def prune(path: Path, now: datetime | None = None, days: int = RETENTION_DAYS) -> int:
    """Drop lines older than ``days``. Returns how many were removed."""
    if not path.exists():
        return 0
    cutoff = (now or _now()) - timedelta(days=days)
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = []
    for line in lines:
        try:
            ts = datetime.fromisoformat(json.loads(line)["ts"])
        except (ValueError, KeyError, TypeError):
            continue  # drop unreadable lines too
        if ts >= cutoff:
            kept.append(line)
    removed = len(lines) - len(kept)
    if removed:
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    return removed


def _prepare(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))


@contextmanager
def start_run(path: Path, command: str, **fields: Any) -> Iterator[RunLog]:
    """Open a run: logs run_start/run_end and makes this run ``current()`` inside the block."""
    _prepare(path)
    prune(path)
    run = RunLog(path, command)
    token = _current.set(run)
    run.event("run_start", command=command, **fields)
    status, error_type = "ok", None
    try:
        yield run
        if run.exit_code:
            status = "failed"
    except SystemExit as exc:
        status = "ok" if exc.code in (0, None) else "failed"
        raise
    except BaseException as exc:
        status, error_type = "error", type(exc).__name__
        raise
    finally:
        run.event(
            "run_end",
            command=command,
            status=status,
            error_type=error_type,
            exit_code=run.exit_code,
            duration_ms=round((time.perf_counter() - run.started) * 1000, 1),
            llm_cost_usd=run.llm_cost_usd,
        )
        _current.reset(token)


def read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events
