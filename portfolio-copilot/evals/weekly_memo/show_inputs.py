"""Write inputs.md: every eval case with the exact facts text the memo model receives.

uv run python evals/weekly_memo/show_inputs.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from scenarios import all_cases

OUT = Path(__file__).with_name("inputs.md")


def main() -> None:
    cases = all_cases()
    lines = [
        "# Weekly memo eval: inputs",
        "",
        "All tickers, prices and amounts are made up. Each case runs through the real facts",
        "builder; the text under each case is exactly what Claude receives.",
        "",
        "| id | tags | week | alerts this week |",
        "|---|---|---|---|",
    ]
    for s, f in cases:
        alerts = ", ".join(sorted({a.check for a in f.week_alerts})) or "none"
        lines.append(f"| {s.case_id} | {', '.join(s.tags)} | {s.description} | {alerts} |")
    for s, f in cases:
        lines += ["", f"## {s.case_id}", "", s.description, "", "````text", f.text, "````"]
    OUT.write_text("\n".join(lines) + "\n")
    print(f"Wrote {OUT} ({len(cases)} cases)")


if __name__ == "__main__":
    main()
