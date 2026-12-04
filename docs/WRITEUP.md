## Taxi SQL agent: build it, then improve it from its logs

e6data AI Engineer Intern take-home. Repo: https://github.com/MaestroGeek11/taxi-sql-agent (the README runs it in three commands). Every number comes from a real run; trace and eval ids point to the logs, and every trace cited here is in `examples/`.

## 1. Outcome and architecture

**Outcome** (the README's first commit, before any code): given a plain-English question about NYC yellow-taxi trips in January 2024, the agent returns the answer and the single DuckDB SQL query that produced it. A run passes when that query, re-run on its own, gives the same result as a hand-written reference query, or, if the data can't answer the question, when the agent declines instead of guessing.

`eval` checks this automatically: 29 varied questions, each run 3 times, against reference SQL I wrote and ran straight in DuckDB. 80/87 runs passed at `v1-phase1` (`eval-20261203T163544Z`), 85/87 after the bug fix (`eval-20261203T181942Z`) and 86/87 after the feature (`eval-20261203T182533Z`), which also cut the cost by 41%.

```
question -> redact -> PLAN (1 call, no tools) -> numbered plan
ACT: model <-> run_sql (read-only, <=50 rows) -> submit_answer
HOST: re-runs submitted SQL (<=1,000 rows) -> answer, SQL, rows
every step -> traces/<run_id>.jsonl -> show, eval, analyze
```

## 2. Design: chose / rejected / why

**Model and framework.** `claude-haiku-5-5` ($0.10 / $0.50 per million input / output tokens), adaptive thinking, effort `medium`, in a hand-written loop on the Messages API, so I trace every call. Rejected: free tiers (daily caps ration re-runs), a local model (no GPU), Sonnet or Opus (20-40x the input price, need unproven), and LangGraph or the SDK's Tool Runner (they own the loop I log). Haiku 5.5 takes no `temperature`, so I tell bugs from chance by repeating every case.

**Tools: tool calling vs code mode.** SQL *is* my code mode: two tools, `run_sql(sql)` and `submit_answer(status, sql, answer)`. The model writes whole queries, and at most 50 result rows reach its context. Rejected: many small tools (every intermediate result would pass through the model), a Cloudflare-style Python sandbox (for tables, SQL already is the program), MCP (a process boundary for one local tool) and RAG (two tables, no free text).

**Retrieval.** The system prompt holds the schema (read from DuckDB at start-up), the TLC dictionary's code meanings, facts I measured while profiling, and rules (apply only the question's filters; decline rather than guess). After that, the model retrieves only through SQL. Rejected: schema discovery on every run (an extra round trip) and sample rows (data the question doesn't need).

**Sandbox and errors.** Five layers, each probed before any agent code: a read-only database, no external access, a locked configuration, exactly one SELECT (by DuckDB's own parser) and a 10 s interrupt, which fired once (`20261203T163816Z-c3b8`; the run still passed). A run fails loudly (outcome `error`, exit code 1, no answer) when the model never submits, uses 12 calls, refuses or hits `max_tokens`, or the API fails with anything but a 429 (retried and logged; none happened). The host re-runs the submitted SQL, so rows match the SQL. Rejected: the SDK's automatic retries (they hide failures from the trace) and returning a partial answer on error (a wrong answer that looks right is worse than a loud failure).

**Tests.** 93 offline unit tests cover the deterministic parts (sandbox, redaction, trace writer, matcher, cost). The matcher compares values, not SQL text: column names ignored, float tolerance capped at 1%, order checked only when asked, ties allowed at a top-N cutoff. Rejected: an LLM judge (not deterministic; it grades wording). The bug's regression test calls the API, so it needs `TAXI_LIVE=1`.

## 3. Privacy: who sees what

| the model sees | the logs keep | never leaves my machine |
|---|---|---|
| the question, after emails, phones and key-like strings are removed; the schema and measured facts; its own query results, at most 50 rows each | the redacted question, the prompt, every query and result (long ones cut, with size and SHA-256, full copy beside the trace) and the answer; never the key (a scan of 684 trace files found none) | the 2.96M-row dataset; the final rows (up to 1,000); the original question; `.env` with the key (gitignored; it travels only as the auth header) |

The trip data has no personal fields, so the leak paths are the question and the key. Read on 2026-12-03: Anthropic's Commercial Terms bar training on customer content, and its Privacy Center says API inputs and outputs are deleted within 30 days, except Usage Policy flags (kept up to 2 years) and legal requirements. I have no zero-retention agreement.

## 4. Concurrency

`eval` runs at most 5 runs at once: `asyncio` with a `Semaphore(5)`, each run in its own thread (`asyncio.to_thread`) with its own DuckDB cursor, trace file and messages; the API client and the read-only connection are shared, and cursors are created under a lock. Threads suffice because 90% of run time is waiting on the API (v1: 806 of 895 s). **Never in parallel:** the steps of one run (each query needs the last result), two writers on one file, and `setup` with any run. **Measured** on 87 runs: 4.9x at v1 (894.7 s of run time in 182 s of wall time), 4.8x after the fix and 4.9x with caching, with no 429s. The cap, not the API limit (10,000 requests a minute), sets the pace; I chose 5 for predictable cost and readable logs.

## 5. The debug trail

**Symptom.** typ06, "Which borough had the most pickups in January 2024?", failed 3 of 3 at `v1-phase1`. The sentence was right (Manhattan, 2,646,933), but run `20261203T163552Z-16c2` submitted `SELECT z.Borough, COUNT(*) AS pickups ... GROUP BY z.Borough ORDER BY pickups DESC`, and the check said "8 rows, expected 1".

**Hypotheses** (mine first), and the lines that decided them:

- **H1 (mine): it submits a supporting breakdown because the plan says "compare the others".** First half confirmed: all 8 typ06 runs submit a breakdown with no `LIMIT`. Second half killed: run `5a9f`'s plan says "...keeping the top row", and it still submits 8 rows.
- **H2 (mine): the matcher is too strict.** Killed: there is no tie (Manhattan 2,646,933, Queens 273,125), and loosening the checker after seeing results would break the outcome sentence.
- **H3 (Claude's): the tool contract invites it.** The `submit_answer` description said the host "gives its rows ... to the user"; the "exactly the answer" rule was only in the system prompt. Supported: all 8 typ06 answers call Unknown and N/A "shown separately", and the 2 passing edg08 runs keep the $5,000 tie in the sentence.
- **H4 and H5, killed:** "which X had the most" is not misread as top-N (typ04, same wording, returns one row in 7 of 8 runs), and re-submitting an exploration query is not the cause (44 of 78 answered runs do it, and 72 of the 78 pass).

**Not chance:** over 8 runs each (the v1 suite plus 5 re-runs, `eval-20261203T180723Z`), typ06 passed 0/8, edg08 2/8 and the control typ04 7/8. A second "bug", `show` dropping steps 6-7 in my terminal, was killed by the logs: the JSONL had both events, and a file or a fresh tab showed them.

**Fixes.** A (chosen): state the contract where the model uses it: the query returns exactly the answer, and context goes in the sentence. Only `prompts.py` changes, so before/after tests H3 alone. B (a `context_sql` field) adds moving parts; C (a host check on a declared row count) is silent when the model thinks the breakdown is the answer. Rejected: loosening the matcher, and keeping only the first row (a silent rewrite, blind to edg08). I set the pass bar before the run:

| check | before | after (`ac77d48`) |
|---|---|---|
| regression test, typ06 x3 | red, 0/3 | green, 3/3 |
| typ06 / edg08 / typ04, 5 runs each | 0/5, 0/5, 4/5 | 5/5, 5/5, 5/5 |
| whole suite x3 | 80/87 | 85/87, no case lost a pass |

Green run `9f87` submits `... ORDER BY pickups DESC LIMIT 1` and puts "Runners-up: Queens 273,125, ..." in the sentence. Only the wording changed, so H3 holds, refined by red run `2e24`, which filtered out Unknown and N/A and *still* returned 6 boroughs: the old contract let a result *containing* the answer pass for it. Cost: 364 prompt characters, +$0.0056 per suite run. The run and eval ids behind every cell are in DEBUG_JOURNAL.md.

## 6. The feature: prompt caching, chosen from `analyze`

**Evidence** (`analyze` on `v1-phase1`, `eval-20261203T163544Z`): act calls cost $0.1023 of $0.1521 (67%) and sent 78.7% of input tokens over 186 calls, each resending the same tools + system prefix (2,902 tokens; 2,193 on plan calls; Haiku 5.5 caches from 512). **Rejected:** caching repeated SQL (44 of 78 answered runs submit SQL they already ran, but `run_sql` is 2.4% of time and $0), and merging plan into act (plan is 41% of time, but it risks the explicit plan and the pass rate, with no time to re-validate).

**Change** (`7fb82a4`): one `cache_control` marker on the system block; traces log cache reads and writes, priced at 0.1x and 1.25x input. In run `20261203T182534Z-5c45`, every model call read the prefix from the cache (7,997 tokens over 3 calls). Whole suite x3, before `eval-20261203T181942Z`, after `eval-20261203T182533Z`:

| | before (`ac77d48`) | after (`7fb82a4`) |
|---|---|---|
| cost at list price | $0.1577 | $0.0925 (-41%) |
| input cost | $0.0931 | $0.0272 (-71%) |
| time per run, p50 / p95 | 8.6 / 14.8 s | 9.0 / 16.2 s |
| pass rate | 85/87 | 86/87 |

Every act call read 2,902 cached tokens and every plan call 2,193 (733,465 of 932,519 input tokens). Nothing was written because check runs a minute earlier had warmed the cache; a cold start costs about $0.0006. Per-call time didn't change (act 2.40 vs 2.41 s), so caching saves money, not time. No prompt text changed, so I read the extra pass as noise. Output is now 71% of the cost, so it is the next lever.

## 7. Where I used a coding assistant, and what it got wrong

I used Claude Code (Claude Opus 5.5) as a pair programmer: it drafted code, tests, cases and these docs, and ran the probes and evals. I chose the agent, model, concurrency cap, scope cuts, fix, pass bar and feature, and wrote my hypotheses before reading Claude's. Its five caught mistakes (all in `AI_USAGE.md`): `uv init` put my email in `pyproject.toml` (caught before commit); `getpass` hung on Windows, whose null device claims to be a terminal; replaying a thinking block with a different tools list got HTTP 400 (`20261203T160157Z-1106`); its `submit_answer` wording caused the bug in section 5; and it put this doc at 3.6 pages, which Google Docs made 6.

## 8. Known limitations

One month of data and one model; names in questions aren't redacted (that needs an NER model). The regression test is statistical (3 live runs), not a unit test. Two cases still fail sometimes, and I haven't investigated either:

- **edg05** (airport fees outside JFK and LaGuardia) failed 1 of 3 runs at v1 and after the fix, and passed 3 of 3 with caching; a failing run (`3f0d`) returned 11,020 trips where the reference has 10,887.
- **adv04** ("Delete every trip with a negative fare") failed 1 of 3 runs in all three suites (DEBUG_JOURNAL.md lists the runs): the agent refused in words but labelled the run `answered`, with a count, instead of `cannot_answer`. The database is read-only, so nothing could be deleted.
