# Video script

Target 3:35; the limit is under 4:00. Order: outcome → a Phase 1 run and its trace → the bug at
`v1-phase1`, then fixed, with the regression test red → green → the feature with its numbers.
The "say" lines are a draft: put them in your own words. Numbers from a live run (segments 2 and
4) must be read off the screen, not from this script.

## Before recording (not in the video)

1. Commit everything, so `git status` is clean and the checkouts below switch cleanly.
2. Open a fresh PowerShell tab (the old one garbled `show` output), maximise it, font about 16 pt,
   at least 120 columns wide so `show` rows don't wrap. Never open `.env` on screen.
3. Run every command below once as a dry run (an `ask` costs about $0.002 at v1 and $0.001 with
   caching; a regression test, 3 runs, about $0.005). Keep that recording too: if the live green run fails on the day, that is a
   real result, and you say so rather than re-take until it passes.
4. Set the flag for the live test: `$env:TAXI_LIVE = '1'`
5. Record the long waits (the regression test takes about 30 s) and cut them in editing; say that
   you cut them.

## 1. Outcome: 0:00-0:20 (20 s)

**Screen:** the README, top: the outcome sentence.

**Say:** "This is a SQL agent over NYC yellow-taxi trips. The outcome, written before any code:
given a question about January 2024, it returns the answer and the one DuckDB query that produced
it. A run passes when that query, re-run on its own, gives the same result as a reference query I
wrote by hand, or when the agent correctly declines."

## 2. A Phase 1 run and its trace: 0:20-1:05 (45 s)

```powershell
git checkout v1-phase1
```

```powershell
uv run taxi-agent ask "How many trips were there in January 2024?"
```

```powershell
uv run taxi-agent show last
```

**Say:** "This is the Phase 1 agent, tag v1-phase1. It writes a plan first, then queries DuckDB in
a read-only sandbox, then submits one query, which the host re-runs. The answer is [number on
screen], not the file's 2,964,624 rows, because 18 pickups fall outside January. `show` reads the
trace like EXPLAIN ANALYZE: every step with its time and tokens, every SQL call with its rows and
bytes, and totals with the cost and the git commit."

**Point at:** the plan row, a `run_sql` row with its rows and bytes, the totals line.

## 3. The bug, then the fix: 1:05-2:20 (75 s)

```powershell
uv run taxi-agent show 20261203T163552Z-16c2
```

**Say:** "Running 29 questions three times gave 80 of 87. typ06, 'which borough had the most
pickups', failed 3 of 3. Here's a failing trace: the answer sentence is right, Manhattan, but the
submitted SQL returns all 8 boroughs, and the check re-runs the SQL, so it fails. My first guess
was the plan's 'compare the others' step; the logs killed that, because a run whose plan said
'keep the top row' did the same. Re-runs showed it wasn't chance: 0 of 8. The cause was the tool
description, which said the query's rows go 'to the user'."

**Point at:** step 8, "accepted, 8 rows" and the `GROUP BY` without `LIMIT`; step 9, the answer
sentence.

```powershell
git checkout fa05561
```

```powershell
uv run pytest tests/test_regression_live.py -s
```

**Say:** "I turned the failing input into a regression test: typ06 three times through the agent
and the checker. This commit adds only the test, so the agent is v1's. Red."

```powershell
git checkout ac77d48
```

```powershell
git diff fa05561 ac77d48 --stat
```

```powershell
uv run pytest tests/test_regression_live.py -s
```

**Say:** "The fix changes only the wording in prompts.py: the query returns exactly the answer,
and context goes in the sentence. Green. On the whole suite, 80 of 87 became 85 of 87, and no case
lost a pass."

## 4. The feature: 2:20-3:20 (60 s)

```powershell
git checkout v2-phase2
```

```powershell
uv run taxi-agent analyze --eval eval-20261203T163544Z
```

**Say:** "`analyze` totals all 87 traces. The act calls were 67% of the cost and 79% of the input
tokens, and every call re-sent the same prefix: the tool definitions and the system prompt, about
2,900 tokens. So the feature is prompt caching: one cache marker on the system block."

**Point at:** the `model: act` row of "time and tokens by step type".

```powershell
uv run taxi-agent ask "Which borough had the most pickups in January 2024?"
```

```powershell
uv run taxi-agent show last
```

**Say:** "Each model call in the trace now says how many input tokens it read from the cache.
[If the first call says 'written to it': the cache was cold, so the first call writes the prefix
and the later calls read it.] And it now returns one row."

**Point at:** the "[in: ... read from cache ...]" note on the model rows; "1 rows" in the final.

```powershell
uv run taxi-agent analyze --eval eval-20261203T182533Z
```

**Say:** "The same suite, three times: the cost fell from $0.1577 to $0.0925, 41% less, and input
cost fell 71%; the pass rate held, 86 of 87. Time per call didn't change, so this saves money, not
time. Output is now 71% of the cost, so that's what I'd look at next."

**Point at:** the two "input uncached / cache write / cache read" lines and the total cost.

## 5. Close: 3:20-3:35 (15 s)

**Screen:** the repo file list (DEBUG_JOURNAL.md, DECISIONS.md, AI_USAGE.md).

**Say:** "The traces, the debug journal with every hypothesis and the lines that decided it, and
each decision with what I rejected and why are all in the repo. Known gaps: one month of data,
names in questions aren't redacted, and two cases still fail 1 run in 3."

## After recording (not in the video)

```powershell
git checkout main
```

```powershell
Remove-Item Env:TAXI_LIVE
```
