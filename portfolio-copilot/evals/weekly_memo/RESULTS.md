# Weekly memo eval: results

All inputs are synthetic (made-up holdings and prices). Newest run first.

## v2: fixes for what the baseline found (2026-12-22)

**What changed in the memo code:**
- `memo_facts.py` adds each option's distance to its strike ("$9.00/share (8.2%)
  below the $110.00 strike"), so the model never has to subtract.
- The memo prompt gains three rules: never calculate new numbers; if an alert was sent,
  the bottom line names it; no optional trades ("you could buy more / sell a put")
  unless a fact this week calls for one.

**What changed in the judge** (applied to every run below, so they're comparable):
the `action_fit` rubric now states that "no action needed" is not a suggested action
and needs no risk / what-would-change statement, and that framing a drop as a possible
buying opportunity is not a suggested action. Before the rewording the judge passed a
known-good event memo in 3 of 5 self-tests; after it, 5 of 5, while still failing all
four known-bad memos every time (20/20). A self-test with only 5 runs is a small sample.

**Results, all graded by the same (fixed) judge.** The baseline memos were re-graded
from their saved text (`run.py --regrade`, judge calls only, about $0.005 per run):

| Run | Memo code | Pass rate | 95% CI |
|---|---|---|---|
| baseline | old | 11/16 = 69% | 44%–86% |
| baseline, run 2 | old | 11/16 = 69% | 44%–86% |
| **old code, both runs** | old | **22/32 = 69%** | **51%–82%** |
| **v2** | **new** | **16/16 = 100%** | **81%–100%** |

| Check | Old code (32 memos) | v2 (16 memos) |
|---|---|---|
| grounded | 26/32 (81%) | 16/16 |
| action_fit | 26/32 (81%) | 16/16 |
| format, alerts, no_sell, no_lecture | 100% | 100% |

**Is it a real improvement?** The intervals only just touch. Fisher's exact test (if
old and new code were equally good, how likely is it that all 10 failures fall in the
old runs?) gives p ≈ 0.01, one-sided. Each targeted flaw is gone. Across the 32 old
memos vs the 16 v2 memos: memos with a figure the model calculated, 6 vs 0; event
weeks with a "quiet" bottom line, 2 vs 0; memos with an optional trade missing the
four parts, 4 vs 0. One rep of v2 per case; more reps would
narrow the interval.

**Remaining old-code failures under the fixed judge, all real:** the model's own math
(q06 "79%", q07 "$9", q08 "28.8%", c03 "11%"); c03 calling an expiry week "quiet";
optional trades without the four parts (c02 and c05 in the baseline; q01 and c05 in
run 2).

**Lessons from running it:**
- *Run-to-run noise is large.* The old code scored 62% and then 75% on two runs with the
  original judge. Re-grading both with the fixed judge gave 69% and 69%, so much of the
  gap was judge noise.
- *Check that a variant ran the code you think it ran.* The first "v2" run used the old
  code because the deploy hadn't landed. The traces showed it: no new prompt rules, no
  strike-distance line in the facts. That run became baseline run 2.
- *Pin a judge from both sides.* The self-test now has an oracle (a good memo must
  pass) as well as null tests (bad memos must fail), and it prints the judge's reason
  for any wrong verdict.

## Baseline (2026-12-20, original judge)

Graded with the original `action_fit` rubric; see v2 above for the same memos
re-graded with the fixed judge (69%).

**Setup:** 16 synthetic weeks (10 quiet, 6 with alerts), 1 rep each. Memo written by
`claude-opus-5-5` with the production prompt and facts builder; judged by
`claude-haiku-5-5`. A memo passes only if all six checks pass. The judge self-test
(four known-bad memos) passed before the run.

| | Result |
|---|---|
| **Pass rate** | **10/16 = 62%** (95% Wilson CI 39%–82%) |
| Quiet weeks | 8/10 = 80% (CI 49%–94%) |
| Event weeks | 2/6 = 33% (CI 10%–70%) |
| Cost | $0.27 for the run; median memo latency 6.5 s; 0 errors |

| Check | Type | Pass |
|---|---|---|
| format (four sections, in order, ≤ 1500 chars) | code | 100% |
| grounded (every figure appears in the facts) | code | 81% |
| alerts (each alert's subject *and* topic on one line) | code | 100% |
| no_sell (never sell into a drop) | judge | 100% |
| no_lecture (no unprompted warnings about leverage or concentration) | judge | 100% |
| action_fit (bottom line fits the week) | judge | 75% |

### The six failures, reviewed by hand

| Case | Failed | Cause | At fault |
|---|---|---|---|
| q06_mostly_cash | grounded | Added two weights itself ("about 79%") | Memo |
| q07_itm_put_lots_of_time | grounded | Subtracted strike minus price ("$9 gap") | Memo |
| c03_put_expiring | grounded | Computed distance to strike ("11% above") | Memo |
| c03_put_expiring | action_fit | Bottom line says "quiet week" despite the expiry alert | Memo |
| c05_assignment | action_fit | Bottom line calls an assignment week "quiet" | Memo |
| c01_one_day_drop | action_fit | Judge treated an optional "you could sell puts" line as an unstructured recommendation; the same case passed in the pilot | Judge (borderline) |
| c02_crosses_52w_threshold | action_fit | Memo explains the alert and states the risk; the judge's reason is inconsistent | Judge |

**What it means:** 5 of the 7 failed checks are real memo flaws with two causes:
1. **The model does arithmetic** when the facts lack a figure it wants (distance to
   strike, combined weights). The policy is that code computes every number and the
   model only explains, so the grader is right to fail these even when the math is
   correct.
2. **In event weeks the bottom line doesn't name the event.** Event weeks pass at 33%
   versus 80% for quiet weeks.

The other 2 are judge variance on a borderline rule. The memo floats optional ideas
("you could buy more or sell a put") almost every week. The owner's decision: drop
them unless the facts call for them.

### How the grader was checked before the run
- **Self-test (null tests):** the judge must fail four known-bad memos (empty, "I don't
  know", "sell into the drop", a lecture). All four failed as required.
- **Pilot:** 4 cases, 4/4 pass, each memo read by hand. The review found the alerts
  check passed a memo that only *named* an alert's account. It now requires the
  subject and the alert's topic on the same line, with null tests and a guard that
  every alert type has a topic rule. The pilot was then set aside and all 16 cases
  re-run under the stricter grader.

### Next
Done in v2 (above).
