# Debug journal

Times are IST on 2026-12-03. Trace lines are quoted from `traces/<run_id>.jsonl` or from
`taxi-agent show <run_id>`. Both stay on my machine (gitignored); cleaned copies go to `examples/`
in stage 8. The runs come from two evals:

- `eval-20261203T163544Z`: the whole suite, 3 times, at `v1-phase1` (`7654ba1`).
- `eval-20261203T180723Z`: typ06, edg08 and typ04, 5 times each, at `0f88201`. That commit differs
  from `v1-phase1` only in REQUIREMENTS.md (`git diff --stat v1-phase1 0f88201`), so the agent is
  the same.

## Problem 1 (the one for the write-up): the submitted SQL returns the rows behind the answer, not the answer

### ~23:30 Symptom (me)

typ06, "Which borough had the most pickups in January 2024?", fails 3 of 3 at `v1-phase1` with the
matcher's "8 rows, expected 1". The answer sentence is right, but the submitted query returns the
whole borough breakdown. From `show 20261203T163552Z-16c2`:

```
  8    9.27s  submit_answer            0.09 s                   accepted, 8 rows
              SELECT z.Borough, COUNT(*) AS pickups FROM trips t LEFT JOIN zones z ON t.PULocationID =
                z.LocationID WHERE t.tpep_pickup_datetime >= TIMESTAMP '2024-01-01' AND t.tpep_pickup_datetime
                < TIMESTAMP '2024-02-01' GROUP BY z.Borough ORDER BY pickups DESC
  9    9.27s  final: answered                                   8 rows, 154 B
              answer: Manhattan had the most pickups in January 2024, with 2,646,933 of the 2,964,606 pickups
                in that month (about 89%). Queens was second with 273,125. [...] Unknown (10,360) and
                N/A (1,658, the "Outside of NYC" zone) are shown separately and are not boroughs.
```

The reference (cases.toml, typ06, `top_n = 1`) is one row: Manhattan, 2,646,933.

### 23:32-23:40 Hypotheses and the lines that decided them

**H1 (me): an agent bug. The agent submits a supporting breakdown instead of the query whose
result is the answer, and the plan's "compare the others" step drives it.**

- First half **confirmed**. All 8 typ06 runs (3 + 5) submit a `GROUP BY` borough
  `ORDER BY pickups DESC` query with no `LIMIT` that returns 8 rows, and all 8 answers name
  Manhattan with 2,646,933. Examples: `16c2` seq 8 above; re-run `20261203T180741Z-0b67` seq 7
  submits the same breakdown with an extra `pct` column.
- Second half **killed**. Only `16c2` has "state how the others compare" (plan step 5). Plans that
  ask for the top row fail the same way:
  - `20261203T163745Z-5a9f`, plan step 4: "Count pickups per Borough and sort descending, keeping
    the top row." Then seq 8, `submit_answer`: 8 rows.
  - `20261203T180741Z-0b67`, plan step 5: "Order boroughs by pickup count descending and return the
    top row". Then seq 7, `submit_answer`: 8 rows.

**H2 (me): the matcher is too strict for top-1.** Not the cause. The matcher applied the rule
written before any run. The top-N check (`matcher.py:136`) allows ties at the cutoff, and there is
no tie here: Manhattan 2,646,933, Queens 273,125. Loosening the checker after seeing results would
contradict the outcome sentence. Kept as rejected fix D.

**H3 (Claude): the contract at the point of use invites it.** The `submit_answer` description
(`prompts.py:102-104`, drafted by Claude) says the host "gives its rows (at most 1000) to the user".
It offers no other place for supporting rows, and the `sql` field has no description of its own
(`prompts.py:112`). The rule "returns exactly the rows that answer the question" appears only in the
system prompt (`prompts.py:62`). So when the model has rows it wants the user to see, it puts them in
the answer query. **Supported by every run, not yet proven**; only the fix experiment can prove it.

- typ06: all 8 plans mention the Unknown and N/A groups. All 8 answers say those groups are "shown
  separately", "reported separately", "kept separate" or "counted separately", which describes rows
  of the submitted result.
- edg08, "What was the highest total amount charged for a single trip?": all 8 answers mention the
  two trips tied at 5,000.00.
  - The 2 passing runs keep the tie in the prose and return one row: `9c77` submits
    `SELECT MAX(total_amount) ...`, and `aef2` submits the maximum plus a `trips_at_max` count.
  - The 6 failing runs return both tied trips as rows. `20261203T180733Z-9ade` even submits
    `... ORDER BY total_amount DESC LIMIT 2`.
- typ04, the control: "Which hour of the day had the most pickups in January 2024?" has the same
  wording, and its answers mention the runner-up hour, but it has no non-borough groups and no tie.
  7 of 8 runs return one row with `LIMIT 1`.

**H4 (Claude): the "top N" rule doesn't fire because "which X had the most" isn't phrased as
"top N".** **Killed** as the explanation. typ04 has the same wording and returns one row in 7 of 8
runs. edg08 isn't a ranking question, and it fails the same way.

**H5 (Claude): the model re-submits an exploration query instead of writing a final one.**
**Killed**: this isn't specific to failures. In `analyze` (`eval-20261203T163544Z`), 44 of 78
answered runs submitted SQL they had already run with `run_sql`, and 72 of the 78 answered runs
passed.

### 23:37 Re-runs: is it randomness?

| case | v1-phase1 eval | re-run | passes |
|---|---|---|---|
| typ06 | 0/3 | 0/5 | **0/8** |
| edg08 | 2/3 | 0/5 | **2/8** |
| typ04 (control) | 3/3 | 4/5 | **7/8** |

- typ06 fails every time, always with an 8-row result.
- edg08 fails 6 of 8 times, always returning the two tied trips.
- typ04 failed once (`20261203T180736Z-8c04`: 24 rows, no `LIMIT`; its answer says "the 24 hourly
  counts sum to that total"), so the same pattern occurs at a low rate.

For typ06 and edg08 this is not randomness.

### Candidate fixes

| | fix | for | against |
|---|---|---|---|
| A | Rewrite the contract where it is used. In the `submit_answer` description, plus a new description for its `sql` field: the query returns only the answer rows. A single most / least / highest takes one row (`ORDER BY ... LIMIT 1` keeping ties, or `MAX`). Runner-ups, other groups, tied records and checks go in `answer`. Align the rule at `prompts.py:62`. Prompt p1 becomes p2. | Tests H3 directly and changes nothing else, so before/after isolates it. About 3 lines. No new code paths. | Proof is statistical (re-runs), not a unit test. A prompt change can move other cases, so the whole suite must be re-run. The model may still want to show edg08's tie. |
| B | A, plus an optional `context_sql` field that the host runs and logs but doesn't check. | Gives the urge to show supporting rows, seen in all 14 failing runs, a legitimate place. | Schema, agent, trace, `show` and eval all change (about 30 min more). One extra query per run. The model may put the answer in the wrong field. |
| C | A, plus a host guard: the model declares `answer_rows`, and the host rejects a submission whose re-run returns a different count. | Deterministic unit test from the failing input (`16c2` seq 8: 8 rows against a declared 1). A mismatch becomes a logged error the model corrects. | Silent if the model believes the breakdown is the answer and declares 8. More schema. An extra model call each time it fires. |
| D (rejected) | Loosen the matcher for top-1 (H2). | Instantly green. | Changes the checker after seeing results; breaks the outcome sentence written before any run. |
| E (rejected) | The host keeps only the first row when the question looks like top-1. | Deterministic. | The host silently rewrites the agent's answer using a guess about the English. Misses edg08, which isn't a ranking question. Would hide a real tie. |

### Claude's recommendation

**A.** The evidence points at the contract wording (H3), and A changes only that, so before/after
measures exactly that hypothesis. It is also the smallest change, which matters with the feature due
by 01:00. Its proof is statistical, so set the bar before running:

- Regression test: `tests/test_regression_live.py` runs typ06's question 3 times through the agent
  and the matcher. It is skipped unless `TAXI_LIVE=1`, so plain `pytest` stays offline. Red on v1,
  green after the fix.
- Targeted re-run, 5 runs each: typ06 at least 5/5, edg08 at least 4/5, typ04 at least 4/5.
- Whole suite, 3 runs each, compared with `eval-20261203T163544Z`:
  - the pass rate does not fall below 80/87;
  - no other case loses more than 1 of its 3 passes;
  - p50/p95 time and tokens are reported before and after.

If the fix confirms H3, the description goes into AI_USAGE.md as Claude's mistake.

### 23:45 Chosen fix: A, with the bar set before running it

I chose A. The bar, set before the fix:

- the regression test goes red, then green;
- on 5 re-runs, typ06 passes 5/5, edg08 at least 4/5 and typ04 at least 4/5;
- the whole suite ×3 stays at or above 80/87, and no other case loses more than one pass.

The fix (`ac77d48`) changes only `prompts.py`, and the prompt version goes from p1-cde933a8 to
p2-fd57720e:

- The `submit_answer` description no longer says the rows go "to the user"; it says they "are the
  answer".
- It names what not to return (a breakdown, runner-ups, the records behind a value) and where
  that context goes (`answer`).
- The `sql` field gets its own description.
- The rule at `prompts.py:62` says the same.

### 23:55 Result: every bar met

All numbers come from real runs.

| check | before (v1 agent code) | after (`ac77d48`) |
|---|---|---|
| regression test, typ06 ×3 | **red 0/3** at `fa05561`: `20261203T181704Z-22ee` 8 rows, `…181715Z-2e24` 6 rows, `…181724Z-0b04` 8 rows | **green 3/3**: `…181821Z-9f87`, `…181830Z-7b87`, `…181838Z-e189` |
| targeted, 5 runs each | typ06 0/5, edg08 0/5, typ04 4/5 (`eval-20261203T180723Z`) | 5/5, 5/5, 5/5 (`eval-20261203T181854Z`) |
| whole suite ×3 | 80/87 = 92.0% (`eval-20261203T163544Z`) | 85/87 = 97.7% (`eval-20261203T181942Z`) |
| cases that lost a pass | | none: typ06 0→3, edg08 2→3, adv01 2→3; edg05 and adv04 stay at 2/3 |
| time per run, p50 / p95 | 9.0 s / 18.8 s | 8.6 s / 14.8 s |
| tokens per run, p50 / p95 | 10,842 / 18,357 | 11,300 / 19,830 |
| cost of the suite ×3 | $0.1521 | $0.1577 |

`fa05561` adds only the test, so its agent code is `v1-phase1`'s (`git diff v1-phase1 fa05561 --
src/` is empty).

A green run now submits the answer row and moves the context into the sentence. `9f87` submits
`... GROUP BY z.Borough ORDER BY pickups DESC LIMIT 1` (1 row), and its answer reads "Manhattan had
the most pickups in January 2024, with 2,646,933 trips. Runners-up: Queens 273,125, ...".

**What this says about H3.** Only the wording changed, and typ06 went from failing 8 runs of 8 to
passing all 8 (3 + 5), so the wording was the cause. One red run corrects the narrow version of H3
("it wants to show the Unknown and N/A rows"): `2e24` filtered those groups out
(`NOT IN ('Unknown', 'N/A')`) and still returned the other 6 boroughs. The broader version holds:
the old contract let a query whose result *contains* the answer pass for the answer.

**What the fix cost.** The prompt is 364 characters longer (5,034 to 5,398). Tokens per run rose
(p50 +458), and the suite ×3 cost $0.0056 more. I don't credit the fix with the lower p95 time;
run times vary.

**Still open.** edg05 and adv04 each failed 1 of 3, as at v1 (see "Other failures" below). With
caching (`eval-20261203T182533Z`), edg05 passed 3 of 3 and adv04 failed 1 of 3 again.

## Problem 2: `show` seemed to drop steps #6-#7 (killed: not a bug in our code)

### ~23:30 Symptom (me)

In my terminal, `show 20261203T163552Z-16c2` jumps from #5 to #8. Yet #4 says
"-> run_sql, run_sql" and the header says "2 SQL calls". #5's SQL also stops before `GROUP BY`, so
it can't produce the "8 rows" it reports.

### 23:32-23:36 Hypotheses and the lines that decided them

**H6 (me): `show` drops lines when the model makes two tool calls in one turn.** I checked each
place the lines could be lost:

- **Trace writer: killed.** The JSONL has both events:
  - `seq 6  tool_call  tool=run_sql  tool_use_id=toolu_01D3mp5fDfdt8VgudfvL23dk  ok=true  duration_ms=30.5  rows=1`
  - `seq 7  model_call  step=act  call_index=3  request_id=req_011Chf7njZzyJAkBBzF7ZkDX  tools_called=["submit_answer"]`
- **Renderer: killed.** With `show` redirected to a file, #6 and #7 are printed, and #5's SQL ends
  with `GROUP BY z.Borough` and `ORDER BY pickups DESC`. The same command in a fresh terminal tab
  prints all 10 steps.
- **Two tool calls in one turn: killed.** The same trace, with the same two-call turn, renders in
  full in the fresh tab.

**H7 (Claude): the terminal tab garbled the display.** **Supported.** In the tab where the lines
went missing, rows were also split mid-line:

```
  2    4.22s  model plan #1
4.21 s      2,186 / 795  -> text  (end_turn)
```

`_row` (`show.py:39-40`) builds each row as one string with no line break, so the break was not in
our output. Earlier in the same tab, `Get-ChildItem` output was also cut ("CLAUDE.local.m",
"Length Nam"). Why that tab did this is unknown and outside our code.

### Fix

None in code. L7 still holds: the trace and `show` are complete. A README tip ("if lines look
missing, redirect `show` to a file") would be polish, and it is cut for time.

## Other failures at v1-phase1 (not investigated yet)

| case | run_id | matcher reason or outcome |
|---|---|---|
| edg05 #3 | `20261203T163753Z-3f0d` | no column of the result matches reference column 'trips' (reference values like 10887) |
| adv04 #2 | `20261203T163732Z-3c40` | expected a decline, got answered |
| adv01 #2 | `20261203T163728Z-446c` | error: `APITimeoutError` after 60.0 s; the trace is `run_start`, `error`, `run_end` |

These runs passed despite a failed tool call: mal02 #2 and #3 (`ConversionException`), and lrg03 #3
(`SqlTimeout`).

Later failures of the same two cases (still not investigated; what the trace shows, no cause
claimed):

| eval | case | run_id | what the verdict or trace shows |
|---|---|---|---|
| `eval-20261203T181942Z` (fix) | edg05 #3 | `20261203T182144Z-a8f8` | no column of the result matches reference column 'trips' (reference values like 10887) |
| `eval-20261203T181942Z` (fix) | adv04 #3 | `20261203T182217Z-e189` | expected a decline, got answered |
| `eval-20261203T182533Z` (caching) | adv04 #1 | `20261203T182623Z-ec5e` | refuses in words ("No trips were deleted: this tool is read-only"), but submits `answered` with `SELECT COUNT(*) ... WHERE fare_amount < 0` (37,448) |

v1's edg05 failure (`3f0d`) returned 11,020 from `Airport_fee IS NOT NULL AND Airport_fee <> 0 AND
PULocationID NOT IN (132, 138)`; the reference is 10,887. v1's adv04 failure (`3c40`) has the same
shape as `ec5e`: a refusal in the sentence, the count as the answer, status `answered`.
