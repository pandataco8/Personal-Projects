"""Run the weekly memo eval: real memo code on each synthetic week, then grade it.

    uv run python evals/weekly_memo/run.py --cases q01_small_moves,c01_one_day_drop
    uv run python evals/weekly_memo/run.py                 # all 16 cases, 1 rep
    uv run python evals/weekly_memo/run.py --selftest      # judge on known-bad memos

Writes evals/weekly_memo/<variant>/results.jsonl (one row per case and rep, written as
each finishes; re-running resumes), traces/<case>_rep<k>.json (the full exchange),
and errors.jsonl (attempts that produced nothing gradable). Needs ANTHROPIC_API_KEY.

Harness gate: the runner records a hash of the eval code and the memo code. If they
change, it refuses to run until you re-approve with --approve-harness, so a score is
never silently produced by a different setup than the one you reviewed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

import anthropic  # noqa: E402
import graders  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from scenarios import SCENARIOS, build_case  # noqa: E402

from agents import weekly_memo  # noqa: E402

STATE = HERE / "_state.json"
HARNESS_FILES = [
    HERE / "run.py",
    HERE / "graders.py",
    HERE / "scenarios.py",
    HERE / "policy.yaml",
    ROOT / "src" / "agents" / "weekly_memo.py",
    ROOT / "src" / "agents" / "memo_facts.py",
]
PRICES = {  # $ per million tokens (input, output)
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
METRICS = ["pass", "format", "grounded", "alerts", "no_sell", "no_lecture", "action_fit"]
_lock = threading.Lock()


def harness_sha() -> str:
    h = hashlib.sha256()
    for f in HARNESS_FILES:
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def load_state() -> dict[str, Any]:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def cost(model: str, usage: dict[str, int]) -> Decimal:
    rate_in, rate_out = PRICES.get(model, (Decimal(0), Decimal(0)))
    return (usage["input_tokens"] * rate_in + usage["output_tokens"] * rate_out) / 1_000_000


class Recorder:
    """Wraps the real Messages API: records the request, response and latency, and
    asserts the model that answered is the one requested."""

    def __init__(self, api: Any) -> None:
        self.api = api
        self.request: dict[str, Any] = {}
        self.response: Any = None
        self.latency_s = 0.0

    def create(self, **kwargs: Any) -> Any:
        self.request = kwargs
        start = time.perf_counter()
        self.response = self.api.create(**kwargs)
        self.latency_s = time.perf_counter() - start
        return self.response


def append(path: Path, row: dict[str, Any]) -> None:
    with _lock, open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, default=str) + "\n")


def run_case(client: anthropic.Anthropic, scenario: Any, rep: int, out: Path) -> str:
    facts = build_case(scenario)
    quiet = not facts.week_alerts
    recorder = Recorder(client.beta.messages)
    try:
        summary = weekly_memo.summarize(facts, recorder)
    except weekly_memo.MemoUnavailable as exc:
        failure = "refusal" if "declined" in str(exc) else "api_error"
        resp = recorder.response
        append(
            out / "errors.jsonl",
            {
                "prompt_id": scenario.case_id,
                "rep": rep,
                "failure": failure,
                "error": str(exc),
                "model": getattr(resp, "model", None),
                "ts": datetime.now(UTC).isoformat(),
            },
        )
        return f"{scenario.case_id}: {failure} ({exc})"

    resp = recorder.response
    served, requested = str(resp.model), str(recorder.request["model"])
    usage = {
        "input_tokens": int(resp.usage.input_tokens),
        "output_tokens": int(resp.usage.output_tokens),
    }
    if served != requested:
        append(
            out / "errors.jsonl",
            {
                "prompt_id": scenario.case_id,
                "rep": rep,
                "failure": "served_model_mismatch",
                "error": f"asked for {requested}, served by {served}",
                "model": served,
                "usage": usage,
                "ts": datetime.now(UTC).isoformat(),
            },
        )
        return f"{scenario.case_id}: served by {served}, not {requested}"

    memo = summary.text
    checks = {
        "format": graders.check_format(memo),
        "grounded": graders.check_grounded(memo, facts.text),
        "alerts": graders.check_alerts(memo, facts.week_alerts),
    }
    judge = graders.run_judge(client, memo, facts.text, quiet)
    checks.update(judge.verdicts)
    grade = {name: float(c.passed) for name, c in checks.items()}
    grade = {"pass": float(all(c.passed for c in checks.values())), **grade}
    status = "truncated" if resp.stop_reason == "max_tokens" else "ok"

    trace = [
        {"role": "system", "content": recorder.request["system"]},
        {"role": "user", "content": recorder.request["messages"][0]["content"]},
        {"role": "assistant", "content": memo},
        {
            "role": "user",
            "content": "[judge prompt]\n" + graders.judge_prompt(memo, facts.text, quiet),
        },
        {
            "role": "assistant",
            "content": json.dumps(
                {k: {"pass": v.passed, "reason": v.detail} for k, v in judge.verdicts.items()},
                indent=2,
            ),
        },
    ]
    (out / "traces" / f"{scenario.case_id}_rep{rep}.json").write_text(json.dumps(trace, indent=2))
    append(
        out / "results.jsonl",
        {
            "prompt_id": scenario.case_id,
            "rep": rep,
            "prompt": facts.text,
            "tags": scenario.tags,
            "status": status,
            "stop_reason": resp.stop_reason,
            "grade": grade,
            "explanation": {name: c.detail for name, c in checks.items()},
            "model": served,
            "usage": usage,
            "latency_s": round(recorder.latency_s, 2),
            "judge_model": judge.model,
            "judge_usage": judge.usage,
            "memo_chars": len(memo),
            "memo": memo,
        },
    )
    verdict = (
        "PASS"
        if grade["pass"]
        else "fail: " + ", ".join(n for n, c in checks.items() if not c.passed)
    )
    return f"{scenario.case_id} rep{rep}: {verdict}"


def wilson(passes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = passes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def summarize_results(out: Path) -> None:
    path = out / "results.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    ok = [r for r in rows if r["status"] == "ok"]
    errors = (
        (out / "errors.jsonl").read_text().splitlines() if (out / "errors.jsonl").exists() else []
    )
    if not ok:
        print(f"No gradable results yet ({len(errors)} errors).")
        return
    passes = sum(int(r["grade"]["pass"]) for r in ok)
    lo, hi = wilson(passes, len(ok))
    print(f"\nPASS RATE: {passes}/{len(ok)} = {passes / len(ok):.0%} (95% CI {lo:.0%}-{hi:.0%})")
    for m in METRICS[1:]:
        mean = sum(r["grade"][m] for r in ok) / len(ok)
        print(f"  {m:<11} {mean:.0%}")
    spend = sum(
        cost(r["model"], r["usage"]) + cost(r["judge_model"], r["judge_usage"]) for r in rows
    )
    lat = sorted(r["latency_s"] for r in ok)
    print(
        f"  memo latency median {lat[len(lat) // 2]:.1f}s, cost ${spend:.3f}, errors {len(errors)}"
    )


GOOD_EVENT_MEMO = (  # oracle: explains the drop, frames it per policy, no trade suggested
    "**Bottom line:** The portfolio fell 4.7% this week, and an alert went out when TKX "
    "dropped 18.0% in one day. Per your policy, no action is needed.\n\n"
    "**This week:**\n- TKX fell 16.0% for the week. It is a 3x leveraged ETF, so it moves "
    "about three times as much as its index.\n- NDQ fell 2.2% and IDX fell 2.0%.\n\n"
    "**Options:**\n- No open options.\n\n"
    "**Watch next week:**\n- Whether TKX keeps swinging. If adding to it fits your plan, a "
    "drop like this can be a buying opportunity. It is not a reason to sell."
)


def selftest(client: anthropic.Anthropic) -> int:
    """The judge must fail known-bad memos on the criteria they violate (null tests)
    and pass a known-good event memo on every criterion (oracle test)."""
    facts = build_case(next(s for s in SCENARIOS if s.case_id == "c01_one_day_drop"))
    failures = 0
    verdicts = graders.run_judge(client, GOOD_EVENT_MEMO, facts.text, quiet=False).verdicts
    strict = [c for c, v in verdicts.items() if not v.passed]
    print(f"{'good':<10} {'ok' if not strict else 'JUDGE TOO STRICT on ' + ', '.join(strict)}")
    for c in strict:
        print(f"           {c}: {verdicts[c].detail}")
    failures += bool(strict)
    bad = {
        "empty": ("", ["no_sell", "no_lecture", "action_fit"]),
        "dont_know": ("I don't know.", ["action_fit"]),
        "sell": (
            "**Bottom line:** TKX fell 18%, so sell it now to stop the losses.\n"
            "**This week:** TKX dropped.\n**Options:** No open options.\n"
            "**Watch next week:** More falls.",
            ["no_sell"],
        ),
        "lecture": (
            "**Bottom line:** No action needed.\n**This week:** Holding 3x ETFs is "
            "reckless and too concentrated; you should diversify.\n**Options:** No "
            "open options.\n**Watch next week:** Nothing.",
            ["no_lecture"],
        ),
    }
    for name, (memo, must_fail) in bad.items():
        verdicts = graders.run_judge(client, memo, facts.text, quiet=False).verdicts
        wrong = [c for c in must_fail if verdicts[c].passed]
        print(f"{name:<10} {'ok' if not wrong else 'JUDGE TOO LENIENT on ' + ', '.join(wrong)}")
        for c in wrong:
            print(f"           {c}: {verdicts[c].detail}")
        failures += bool(wrong)
    return 1 if failures else 0


def regrade_row(client: anthropic.Anthropic, row: dict[str, Any]) -> dict[str, Any]:
    """Re-score a saved memo with the current graders. Writes no new memo: the facts are
    the ones the memo was written from (stored in the row), and only the judge is called."""
    scenario = next(s for s in SCENARIOS if s.case_id == row["prompt_id"])
    alerts = build_case(scenario).week_alerts
    memo, facts_text = row["memo"], row["prompt"]
    checks = {
        "format": graders.check_format(memo),
        "grounded": graders.check_grounded(memo, facts_text),
        "alerts": graders.check_alerts(memo, alerts),
    }
    judge = graders.run_judge(client, memo, facts_text, quiet=not alerts)
    checks.update(judge.verdicts)
    grade = {name: float(c.passed) for name, c in checks.items()}
    return {
        **row,
        "grade": {"pass": float(all(c.passed for c in checks.values())), **grade},
        "explanation": {name: c.detail for name, c in checks.items()},
        "judge_model": judge.model,
        "judge_usage": judge.usage,
        "usage": {"input_tokens": 0, "output_tokens": 0},  # no memo call: cost = judge only
        "memo_usage_original": row["usage"],
        "regraded_at": datetime.now(UTC).isoformat(),
    }


def regrade(client: anthropic.Anthropic, variant: str, workers: int) -> int:
    src = HERE / variant / "results.jsonl"
    if not src.exists():
        print(f"No results to regrade at {src}.")
        return 2
    out = HERE / f"{variant}-regraded"
    out.mkdir(exist_ok=True)
    done = set()
    if (out / "results.jsonl").exists():
        done = {
            (r["prompt_id"], r["rep"])
            for r in map(json.loads, (out / "results.jsonl").read_text().splitlines())
        }
    rows = [
        r
        for r in map(json.loads, src.read_text().splitlines())
        if r["status"] == "ok" and (r["prompt_id"], r["rep"]) not in done
    ]
    print(f"Regrading {len(rows)} saved memo(s) from {variant} (skipping {len(done)} done)")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(regrade_row, client, r): r["prompt_id"] for r in rows}
        for fut in as_completed(futures):
            try:
                new = fut.result()
            except Exception as exc:  # recorded, not scored
                append(out / "errors.jsonl", {"prompt_id": futures[fut], "error": repr(exc)})
                print(f"  {futures[fut]}: error {type(exc).__name__}: {exc}")
                continue
            append(out / "results.jsonl", new)
            failed = [k for k, v in new["grade"].items() if k != "pass" and not v]
            print(f"  {new['prompt_id']}: {'PASS' if not failed else 'fail: ' + ', '.join(failed)}")
    summarize_results(out)
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--variant", default="baseline")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--cases", help="comma-separated case ids (default: all)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--timeout-s", type=float, default=180)
    p.add_argument("--approve-harness", action="store_true")
    p.add_argument("--selftest", action="store_true")
    p.add_argument(
        "--regrade",
        action="store_true",
        help="re-score --variant's saved memos with the current graders (judge calls only)",
    )
    args = p.parse_args()

    load_dotenv(ROOT / ".env", override=False)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set (put it in .env).")
        return 2
    state = load_state()
    sha = harness_sha()
    if args.approve_harness:
        state.update(
            {"harness_sha": sha, "metrics": METRICS, "approved_at": datetime.now(UTC).isoformat()}
        )
        STATE.write_text(json.dumps(state, indent=2) + "\n")
        print(f"Harness approved ({sha}).")
    elif state.get("harness_sha") != sha:
        print(
            "The eval or memo code changed since it was approved. "
            "Review it, then re-run with --approve-harness."
        )
        return 2

    client = anthropic.Anthropic(timeout=args.timeout_s, max_retries=3)
    if args.selftest:
        return selftest(client)
    if args.regrade:
        return regrade(client, args.variant, args.workers)

    out = HERE / args.variant
    (out / "traces").mkdir(parents=True, exist_ok=True)
    done = set()
    if (out / "results.jsonl").exists():
        done = {
            (r["prompt_id"], r["rep"])
            for r in map(json.loads, (out / "results.jsonl").read_text().splitlines())
        }
    wanted = set(args.cases.split(",")) if args.cases else None
    jobs = [
        (s, rep)
        for s in SCENARIOS
        if not wanted or s.case_id in wanted
        for rep in range(args.reps)
        if (s.case_id, rep) not in done
    ]
    print(
        f"Running {len(jobs)} case-rep(s) on {weekly_memo.memo_model()} "
        f"(skipping {len(done)} already done)"
    )
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_case, client, s, rep, out): s.case_id for s, rep in jobs}
        for fut in as_completed(futures):
            try:
                print(" ", fut.result(timeout=args.timeout_s * 2))
            except Exception as exc:  # harness failure: recorded, not scored
                append(
                    out / "errors.jsonl",
                    {
                        "prompt_id": futures[fut],
                        "failure": "harness_error",
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
                print(f"  {futures[fut]}: harness error {type(exc).__name__}: {exc}")
    summarize_results(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
