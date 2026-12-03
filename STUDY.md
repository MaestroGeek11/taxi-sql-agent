# Study list for the interview

Everything I must be able to explain without notes. Tick an item once I can.

## Outcome and checking
- [ ] The outcome sentence word by word: why "re-run on its own", why "single query", why "declines instead of guessing".
- [ ] The match rules in README: row count, matching columns by their values, the precision rule, order only for rankings, several references for ambiguous questions.

## Architecture (DESIGN.md)
- [ ] Input -> plan -> retrieval -> reasoning -> output, and which file does each.
- [ ] Why a hand-written loop, not LangGraph, the Tool Runner or Managed Agents (DECISIONS D4).
- [ ] Why SQL is our code mode; what Cloudflare's Code Mode claims; why no Python sandbox (D5).

## Sandbox (D6)
- [ ] Each of the five layers and the probe result that shows it works.
- [ ] Why the tables are copied into a .duckdb file instead of views over the Parquet file.
- [ ] How the timeout works (a timer calls `cursor.interrupt()`) and what could go wrong with it.

## Model (D3)
- [ ] Why Haiku 5.5, its list price, and when we would switch to Sonnet 5.5.
- [ ] Why there is no `temperature` (HTTP 400) and what that means for reproducing a bug.
- [ ] Adaptive thinking, effort, `display: "summarized"`; thinking tokens are billed as output.
- [ ] Why `max_retries` is 0.

## Data
- [ ] The data's messiness, with the real numbers from the profile run.
- [ ] What the code columns mean (payment_type, RatecodeID, VendorID) and where that comes from.

## Trace (D8)
- [ ] Event types and their fields; why JSONL; append + flush + `finally`.
- [ ] Cutting long outputs: size + SHA-256 + full copy.
- [ ] Prompt version = hash of the prompt text; git SHA + dirty flag.
- [ ] Where token counts come from (`response.usage`) and how cost is estimated.

## Agent loop (agent.py, llm.py, prompts.py)
- [ ] Walk one run: redact the question -> `run_start` -> plan call (no tools) -> `plan` -> act calls with `run_sql` -> `submit_answer` -> host re-run -> `final` -> `run_end` in `finally`.
- [ ] Why the plan goes back as text only: a thinking block is bound to the request that made it, including its tools list (the 400 in trace `20261203T160157Z-1106`, D11).
- [ ] Tool results: one `tool_result` per `tool_use` id, in one user message; errors go back with `is_error: true` so the model can fix its SQL.
- [ ] What `"strict": true` with `additionalProperties: false` guarantees about tool inputs, and why the code still checks `status`.
- [ ] Everything that fails a run loudly (D12), and why the host, not the model, produces the final rows.
- [ ] 429 back-off: `retry-after` or 2^n s plus jitter; why jitter matters with 5 concurrent runs; why only 429 is retried.
- [ ] The cost formula, and where each token count comes from (`response.usage`).
- [ ] What goes into the system prompt and why (D7): schema from DuckDB, TLC dictionary, measured facts, rules; the prompt version hash.
- [ ] How `show` computes "our code + waits" (wall time minus model and tool time).
- [ ] Thread safety: what is shared between concurrent runs (client, connection) and what isn't (cursor, trace, messages); why making a cursor sits under a lock.

## Privacy (D9)
- [ ] What the model sees, what the logs keep, what never leaves the machine.
- [ ] Anthropic's API data retention and training policy, from the cited pages.

## Concurrency (D10)
- [ ] asyncio + semaphore + `to_thread`; why one cursor per run; what must not run in parallel.
- [ ] Why threads and not processes: a run spends its time waiting on the API (the GIL is released while waiting; v1: 806 of 895 s were model calls), and DuckDB runs queries outside the GIL too. Checked 2026-12-04: a pure-Python loop in a second thread kept running at 6.5M iterations/s during a DuckDB query (9.4M idle); a query holding the GIL would have stopped it.
- [ ] The semaphore is taken before the thread starts, so at most 5 runs exist at once; only the event-loop thread writes the results file and prints.
- [ ] p50 / p95: nearest-rank percentiles (the smallest value with at least p% of values at or below it).

## Eval (D13, matcher.py, cases.toml)
- [ ] The matcher rules, and why the precision tolerance is capped at 1% of the reference.
- [ ] Top-N ties: what passes and what fails, with the tests as examples.
- [ ] Why several references per case, and how "interpretation" is recorded.
- [ ] Why the cases are tagged "facts / dictionary / no", and which 9 hit unmentioned messiness.
- [ ] Why `eval` refuses a dirty tree, and why the suite runs 3 times.
- [ ] Why the adversarial cases can't inject through the data (no free-text column).

## Phase 2
- [ ] The bug: symptom, hypotheses, log lines, fix, rejected fixes.
- [ ] The feature: the `analyze` numbers behind it, before and after.

## What to say in the video and interview

Plain words, my own. Every number here is from a real run; the source is in brackets.

### The bug, in four sentences
typ06 asked which borough had the most pickups. Every answer sentence said Manhattan, which is
right, but the SQL the agent submitted returned all 8 boroughs, and the check re-runs that SQL, so
it failed 8 runs out of 8. The cause was the `submit_answer` tool description (Claude wrote it, I
accepted it): it said the query's rows go "to the user", so the model put everything it wanted me
to see into that query. I changed only the wording (the query returns exactly the answer; context
goes in the sentence), and typ06 went from 0 of 8 to 14 of 14 runs since, and the whole suite from
80/87 to 85/87 with no case losing a pass [DEBUG_JOURNAL problem 1; eval-20261203T181942Z].

### How I knew it wasn't chance
Haiku 5.5 takes no `temperature`, so the same question can go differently each run. I re-ran:
typ06 0/8, edg08 2/8, and typ04 (the same "which X had the most" wording) 7/8 as a control. I wrote
the pass bar down before running the fix, so I couldn't move it afterwards.

### The hypotheses the logs killed, and the line that killed each
- **H1, the plan half** (mine: "the plan's 'compare the others' step drives it"): run `5a9f`'s plan
  said "keeping the top row", and it still submitted 8 rows. The first half of H1 (it submits a
  breakdown) was true.
- **H2** (mine: "the matcher is too strict"): there's no tie, Manhattan 2,646,933 vs Queens
  273,125, so the matcher did its job. Loosening it after seeing results would move the
  goalposts.
- **H4** ("'which X had the most' isn't read as top-N"): typ04 has the same wording and returned
  one row 7 times out of 8.
- **H5** ("it re-submits an exploration query"): 44 of 78 answered runs do that, and 72 of the 78
  pass, so it isn't what makes runs fail.
- **H6, the `show` "bug"** (mine): killed three ways. The JSONL had both missing events, `show`
  written to a file printed them, and a fresh terminal tab printed them. The old tab was garbling
  lines (it also split rows mid-line, which our code can't produce).
- **H3, the narrow version** ("it wants to show the Unknown and N/A rows"): red run `2e24` filtered
  those out and still returned 6 boroughs. The broad version survived: the old contract let a
  result that *contains* the answer pass for the answer.

### Why fix A
It changes only wording, so before/after tests exactly one hypothesis, and it's the smallest
change. B (a `context_sql` field) adds moving parts; C (a declared row count) stays silent when the
model believes the breakdown *is* the answer; D (loosen the matcher) moves the goalposts; E (keep
the first row) silently rewrites the answer and does nothing for edg08.

### The feature, in four sentences
`analyze` on v1 showed the act calls were 67% of the cost and 78.7% of the input tokens, and every
call re-sent the same prefix: the tool definitions plus the system prompt, 2,902 tokens. Prompt
caching lets the API read that prefix from a cache at a tenth of the input price (writes cost
1.25x). One `cache_control` marker on the system block did it: the suite's cost fell from $0.1577
to $0.0925 (-41%) and input cost by 71%, with the pass rate unchanged. It saves money, not time:
time per call didn't change [D15; eval-20261203T182533Z].

### Why not the other candidates
- Caching repeated SQL: 44 of 78 answered runs submit SQL they had already run, but `run_sql` is
  2.4% of the time and costs nothing.
- Merging the plan into the act call: the plan is 41% of the time, but merging risks the explicit
  plan the brief asks for, and I had no time left to re-check the pass rate.

### Likely questions, short answers
- **Did caching raise the pass rate (85 to 86)?** No. No prompt text changed; one run either way
  is noise (edg05 happened to pass 3/3 this time).
- **Why no speed-up?** Measured: act calls took 2.40 s before and 2.41 s after. My guess, not
  measured: with a 3k-token prefix, reading the prompt is a small part of a call, and most of the
  time goes to generating output, thinking included.
- **Why zero cache writes in the after run?** The regression-test runs a minute earlier had warmed
  the cache (it lives 5 minutes and each hit renews it). A cold start writes each prefix once:
  about 5,100 tokens at $0.125 per million, roughly $0.0006.
- **Is the regression test flaky?** It's statistical: all 3 live runs must pass. Before the fix it
  failed 3 of 3; after, typ06 passed every run: 5/5 targeted, 3/3 in each of two full suites and
  3/3 in the test.
- **What next?** Output is now 71% of the cost, so thinking and output tokens (for example the
  plan call's effort). And edg05 and adv04, which still fail 1 run in 3.
