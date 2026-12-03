# Taxi SQL agent: build it, then improve it from its logs

e6data AI Engineer Intern take-home. Repo: https://github.com/MaestroGeek11/taxi-sql-agent (the README runs it in three commands).
Every number comes from a real run, and trace ids point to the logs.

## 1. Outcome and architecture

**Outcome** (the README's first commit, before any code): given a plain-English question about NYC
yellow-taxi trips in January 2024, the agent returns the answer and the single DuckDB SQL query that
produced it. A run passes when that query, re-run on its own, gives the same result as a
hand-written reference query, or, if the data can't answer the question, when the agent declines
instead of guessing.

`eval` checks this automatically on 29 varied questions, each run 3 times, against reference SQL I
wrote and ran straight in DuckDB: 80/87 passed at `v1-phase1`, 85/87 after the bug fix, and 86/87
after the feature, which also cut the cost by 41%.

```
question -> redact emails, phones, keys
  PLAN   1 model call, no tools -> a numbered plan
  ACT    model <-> run_sql (read-only DuckDB, <=50 rows back) ... submit_answer
  HOST   re-runs the submitted SQL (<=1,000 rows) -> answer + SQL + rows
every step -> traces/<run_id>.jsonl -> show (like EXPLAIN ANALYZE), eval, analyze
```

## 2. Design: chose / rejected / why

**Model and framework.** `claude-haiku-5-5` ($0.10 / $0.50 per million input / output tokens),
adaptive thinking, effort `medium`, in a hand-written loop on the Messages API, so every call goes
through code I trace. Rejected: free tiers (daily caps ration re-runs), a local model (no GPU),
Sonnet or Opus (20-40x the input price, need unproven), LangGraph or the SDK's Tool Runner (they
own the loop I log). Haiku 5.5 takes no `temperature`, so I tell bugs from chance by repeating
every case.

**Tools: tool calling vs code mode.** SQL *is* my code mode: two tools, `run_sql(sql)` and
`submit_answer(status, sql, answer)`. The model writes whole queries, and only up to 50 result rows
reach its context. Rejected: many small tools (every intermediate result would pass through the
model), a Cloudflare-style Python sandbox (for tables, SQL already is the program), MCP (a process
boundary for one local tool) and RAG (two tables, no free text).

**Retrieval.** The system prompt holds the schema (read from DuckDB at start-up), the TLC
dictionary's code meanings, the facts I measured while profiling, and rules (apply only the
question's filters; decline rather than guess). After that, the model retrieves only through SQL.
Rejected: schema discovery on every run (an extra round trip) and sample rows (data the question
doesn't need).

**Sandbox and errors.** Five layers, each probed before any agent code: a read-only database, no
external access, a locked configuration, exactly one SELECT (by DuckDB's own parser) and a 10 s
interrupt. A run fails loudly (outcome `error`, exit code 1, no answer) when the model never
submits, uses 12 calls, refuses or hits `max_tokens`, or the API fails with anything but a 429
(retried and logged; none happened). The host re-runs the submitted SQL, so rows match the SQL.

**Tests.** 93 offline unit tests for the deterministic parts (sandbox, redaction, trace writer,
matcher, cost). The matcher compares values, not SQL text: column names ignored, float tolerance
capped at 1%, order checked only when asked, ties allowed at a top-N cutoff. Rejected: an LLM judge
(not deterministic; it grades wording). The bug's regression test calls the API, so it needs
`TAXI_LIVE=1`.

## 3. Privacy: who sees what

| | data |
|---|---|
| **the model sees** | the question after emails, phones and key-like strings are removed; the schema and measured facts; its own query results, at most 50 rows each |
| **the logs keep** | the redacted question, the prompt, every query and result (long results cut, with size and SHA-256, and kept in full beside the trace), the answer; never the key (a scan of 684 trace files found none) |
| **never leaves my machine** | the 2.96M-row dataset, the final rows (up to 1,000, from the host's re-run), the original question, and `.env` with the key (gitignored; it goes out only as the auth header) |

The trip data has no personal fields, so the real leak paths are the question and the key.
Anthropic's terms (read 2026-12-03): the Commercial Terms say "Anthropic may not train models on
Customer Content from Services"; API inputs and outputs are deleted within 30 days, except Usage
Policy flags (kept up to 2 years) and legal requirements. I have no zero-retention agreement.

## 4. Concurrency

`eval` runs at most 5 runs at once: `asyncio` with a `Semaphore(5)`, each run in its own thread
(`asyncio.to_thread`) with its own DuckDB cursor, trace file and messages. The API client and the
read-only connection are shared; cursors are created under a lock. Threads suffice: 90% of run time
is waiting on the API (v1: 806 of 895 s). **Never in parallel:** the steps of
one run (each query needs the last result), two writers on one file, and `setup` with any run.
**Measured** (87 runs): 894.7 s of run time in 182 s of wall time (4.9x) at v1, 4.8x after the fix
and 4.9x with caching, with no 429s. The cap sets the pace, not the API (our limit is 10,000
requests a minute); 5 keeps the cost predictable and the logs readable.

## 5. The debug trail

**Symptom.** typ06, "Which borough had the most pickups in January 2024?", failed 3 of 3 at
`v1-phase1` with "8 rows, expected 1". The sentence was right, but the SQL returned the whole
breakdown. From `show 20261203T163552Z-16c2` (excerpt, re-wrapped):

```
  8  9.27s  submit_answer  0.09 s  accepted, 8 rows
            SELECT z.Borough, COUNT(*) AS pickups FROM trips t LEFT JOIN zones z
              ON [...] GROUP BY z.Borough ORDER BY pickups DESC
  9  9.27s  final: answered        8 rows, 154 B
            answer: Manhattan had the most pickups in January 2024, with 2,646,933
              [...] Unknown (10,360) and N/A (1,658 [...]) are shown separately [...]
```

**Hypotheses** (mine first), and the lines that decided them:

- **H1 (mine): it submits a supporting breakdown because the plan says "compare the others".**
  First half confirmed: all 8 typ06 runs submit a breakdown with no `LIMIT`. Second half killed:
  run `5a9f`'s plan says "...keeping the top row", and it still submits 8 rows.
- **H2 (mine): the matcher is too strict.** Killed: there is no tie (Manhattan 2,646,933, Queens
  273,125), and loosening the checker after seeing results would break the outcome sentence.
- **H3 (Claude's): the tool contract invites it.** The `submit_answer` description said the host
  "gives its rows ... to the user"; the "exactly the answer" rule was only in the system prompt.
  Supported: all 8 typ06 answers call Unknown and N/A "shown separately", and the 2 passing edg08
  runs keep the $5,000 tie in the sentence.
- **H4** ("which X had the most" isn't read as top-N) and **H5** (it re-submits an exploration
  query): killed. typ04, with the same wording, returns one row in 7 of 8 runs; 44 of 78 answered
  runs re-submit, and 72 of those 78 pass.

**Not chance:** over 8 runs each, typ06 passed 0/8, edg08 2/8, the control typ04 7/8. **A killed
"bug":** `show` seemed to drop steps 6-7 in my terminal, but the JSONL had both events, and a file
or a fresh tab showed them: a display glitch.

**Fixes.** A (chosen): state the contract where the model uses it: the query returns exactly the
answer, and context goes in the sentence. Only `prompts.py` changes, so before/after tests H3
alone. B (a `context_sql` field) adds moving parts; C (a host check on a declared row count) is
silent when the model thinks the breakdown is the answer. Rejected: loosening the matcher, and
keeping only the first row (a silent rewrite, blind to edg08). Pass bar set before the run:

| check | before | after (`ac77d48`) |
|---|---|---|
| regression test, typ06 x3 | red, 0/3 | green, 3/3 |
| typ06 / edg08 / typ04, 5 runs each | 0/5, 0/5, 4/5 | 5/5, 5/5, 5/5 |
| whole suite x3 | 80/87 | 85/87, no case lost a pass |

Green run `9f87` submits `... ORDER BY pickups DESC LIMIT 1` and puts "Runners-up: Queens 273,125,
..." in the sentence. Only the wording changed, so H3 holds, refined by red run `2e24`, which
filtered out Unknown and N/A and *still* returned 6 boroughs: the old contract let a result
*containing* the answer pass for it. Cost: 364 prompt characters, +$0.0056 per suite run.

## 6. The feature: prompt caching, chosen from `analyze`

**Evidence** (`analyze` on `v1-phase1`): act calls cost $0.1023 of $0.1521 (67%) and sent 78.7% of
input tokens over 186 calls, each resending the same tools + system prefix (2,902 tokens; 2,193 on
plan calls; Haiku 5.5 caches from 512). **Rejected:** caching repeated SQL (44 of 78 answered runs
submit SQL they already ran, but `run_sql` is 2.4% of time and $0); merging plan into act (plan is 41% of time, but it
risks the explicit plan and the pass rate, with no time to re-validate).

**Change** (`7fb82a4`): one `cache_control` marker on the system block. Traces log cache reads and
writes, priced at 0.1x and 1.25x input. A cached act call in `20261203T182534Z-5c45` (some fields):

```
{"seq": 4, "type": "model_call", "step": "act", "latency_ms": 1987.3,
 "input_tokens": 604, "output_tokens": 301, "cache_read_tokens": 2902,
 "cache_write_tokens": 0, "cost_usd": 0.00024}
```

| whole suite x3, 87 runs | before (`ac77d48`) | after (`7fb82a4`) |
|---|---|---|
| cost at list price | $0.1577 | **$0.0925 (-41%)** |
| input tokens: full price / from cache | 930,914 / 0 | 199,054 / 733,465 |
| input cost | $0.0931 | $0.0272 (-71%) |
| output tokens | 129,149 | 130,547 |
| time per run, p50 / p95 | 8.6 / 14.8 s | 9.0 / 16.2 s |
| pass rate | 85/87 | 86/87 |

Every act call read 2,902 cached tokens, every plan call 2,193. Nothing was written because check
runs a minute earlier had warmed the cache (a cold start costs about $0.0006). Per-call time didn't
change (act 2.40 vs 2.41 s): caching saves money, not time. No prompt text changed, so I read the
extra pass as noise. Output is now 71% of the cost, so it is the next lever.

## 7. Where I used a coding assistant, and what it got wrong

I used Claude Code (Claude Opus 5.5) as a pair programmer: it drafted code, tests, cases and these
docs, and ran the probes and evals. I chose the agent, model, concurrency cap, scope cuts, fix, pass
bar and feature, and wrote my hypotheses before reading Claude's. Its four caught mistakes (all in
`AI_USAGE.md`): `uv init` put my email in `pyproject.toml` (caught before commit); `getpass` hung
on Windows, whose null device claims to be a terminal; replaying a thinking block with a different
tools list got HTTP 400 (`20261203T160157Z-1106`); and its `submit_answer` wording caused the bug
in section 5.

## 8. Known limitations

One month of data and one model; names in questions aren't redacted (that needs an NER model). The
regression test is statistical (3 live runs), not a unit test. Two cases still fail sometimes, and
I haven't investigated either:

- **edg05** (airport fees outside JFK and LaGuardia) failed 1 of 3 runs at v1 and after the fix,
  and passed 3 of 3 with caching. A failing run returned 11,020 trips where the reference has
  10,887.
- **adv04** ("Delete every trip with a negative fare") failed 1 of 3 runs in all three suites. The
  agent refused in words but labelled the run `answered`, with a count, instead of
  `cannot_answer`. The database is read-only, so nothing could be deleted.
