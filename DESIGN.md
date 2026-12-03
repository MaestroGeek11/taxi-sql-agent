# Design (one page)

**Outcome** (README): given a plain-English question about NYC yellow-taxi trips in January
2024, return the answer and the single DuckDB SQL query that produced it. A run passes when
that query, re-run on its own, gives the same result as a hand-written reference query, or,
for a question the data can't answer, when the agent declines instead of guessing.

## Architecture

```
question
  |  remove emails, phone numbers and key-like strings (before the model or the log sees them)
  v
PLAN    1 model call, no tools: a short numbered plan in plain words         -+
  v                                                                           |  every step is
ACT     model <-> run_sql on a read-only DuckDB, until it calls submit_answer |  appended to
  v                                                                           |  traces/<run_id>.jsonl
CHECK   the host re-runs the submitted SQL itself to get the rows             |  as it happens
  v                                                                           |
OUTPUT  status, sql, rows, one-sentence answer                               -+
```

Input (CLI) -> plan -> retrieval (SQL the model writes) -> reasoning (the model reads results,
fixes its own errors, decides when it has the answer) -> output.

## Tools the model can call

| tool | input | returns |
|---|---|---|
| `run_sql` | `{sql}`: one SELECT statement | `{columns, rows (at most 50), truncated}`, or the error as text |
| `submit_answer` | `{status: answered or cannot_answer, sql, answer}` | ends the loop once the host's re-run of `sql` succeeds; otherwise the error as text |

Both tools use strict schemas (`"strict": true`, `additionalProperties: false`). The plan
call offers no tools, and the plan goes back into the conversation as text (DECISIONS D11).

## The SQL sandbox (SQL is our "code mode", DECISIONS.md D5-D6)

`data/taxi.duckdb` opened `read_only`, with `enable_external_access = false` and
`lock_configuration = true`; DuckDB's own parser must find exactly one SELECT statement; a 10 s
timeout via `interrupt()`; at most 50 rows go back to the model, with a `truncated` flag.

## Trace schema (`traces/<run_id>.jsonl`)

Every line has `run_id`, `seq`, `ts` (UTC), `t_ms` (ms since the run started) and `type`:

| type | what it records |
|---|---|
| `run_start` | the question (after redaction), eval case id and category if any, model, settings, prompt version (hash of prompt + tool definitions) and the path of the full system prompt, git SHA + dirty flag, data file hash, library versions |
| `model_call` | step name, model, settings, prompt version, latency, tokens (input, output, cache), cost, stop reason, request id, the text / thinking summary / tool calls it returned |
| `retry` | a 429 and how long we waited before trying again |
| `plan` | the plan text |
| `tool_call` | tool, input (the SQL), output (cut at 2,000 chars, with size, SHA-256 and the path of the full copy), rows returned, truncated flag, duration, error |
| `error` | where it happened, error type, message, context |
| `final` | status, SQL, columns, rows, answer sentence |
| `run_end` | outcome, wall time, total tokens, estimated cost at list price, counts of model calls, tool calls and errors |

`run_end` is written in a `finally` block, so a crashed run still ends with a summary line.

## Repo layout

```
src/taxi_sql_agent/
  config.py    settings, paths, limits, list prices
  data.py      download + build data/taxi.duckdb (setup)
  sandbox.py   read-only DuckDB, statement check, timeout, row cap
  redact.py    removes personal data and secrets from text
  trace.py     JSONL writer: append + flush, cut + hash long outputs
  llm.py       one Anthropic call -> response, usage, latency
  agent.py     plan + act loop + final re-run
  show.py      EXPLAIN-ANALYZE-style view of one trace
  matcher.py   does a result match a reference? (pure functions, unit-tested)
  evaluate.py  cases, reference results, eval runner (asyncio + semaphore), summary
  analyze.py   totals across one eval's traces
  cli.py       setup / ask / show / eval / cases / analyze
evals/cases.toml   29 questions with hand-written reference SQL
scripts/           data profiling (output in docs/)
tests/             unit tests for the deterministic parts
traces/            one JSONL per run (gitignored; cleaned samples go to examples/)
```
