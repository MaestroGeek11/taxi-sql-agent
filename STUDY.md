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
- [ ] Why threads and not processes: a run spends its time waiting on the API (the GIL is released while waiting), and DuckDB runs queries outside the GIL too.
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
