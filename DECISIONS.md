# Decisions

Every significant choice, written as **chose / rejected / why**. Numbers come only from real
runs; where a number isn't measured yet, the entry says so.

## D1. Which agent (2026-12-03)
- **Chose:** a SQL agent over one month of NYC TLC yellow-taxi trips (Parquet) plus the
  taxi-zone lookup (CSV). It answers a question and returns the SQL that produced the answer.
- **Rejected:** release notes for an open-source query engine (apache/datafusion) built from
  the GitHub API.
- **Why:** the data is local, so retrieval has no rate limits; ground truth is hand-written SQL
  run straight in DuckDB, independent of the agent; the data is genuinely messy (nulls,
  negative fares, out-of-month timestamps, zone joins); and it is e6data's world: SQL over
  lakehouse files. The GitHub route would have spent our four hours on the unauthenticated
  rate limit and pagination, and this machine has no `gh` CLI.

## D2. Data: January 2024, loaded as-is into one DuckDB file
- **Chose:** `yellow_tripdata_2024-01.parquet` and `taxi_zone_lookup.csv`, downloaded once by
  `setup` and loaded unchanged into `data/taxi.duckdb` as tables `trips` and `zones`.
- **Rejected:** (a) TPC-H generated locally: clean synthetic data, so no real-world bugs to
  find; (b) several months: a bigger download and no new kind of failure; (c) Iceberg: a
  catalog layer that adds setup and nothing to the outcome; (d) views over the Parquet file:
  the agent would need file access at query time, which we switch off (D6); (e) cleaning the
  data at load time: it would hide the messiness the logs should expose and silently change
  answers. Questions state their own filters instead.
- **Why:** the smallest real dataset that still has the mess, in one file the sandbox can open
  read-only. Measured by `scripts/profile_data.py` (output in `docs/data_profile.txt`):
  2,964,624 trips; 18 pickups outside January 2024 (the earliest in 2002); 56 trips that end
  before they start; 140,162 rows with null `passenger_count`, `RatecodeID`,
  `store_and_fwd_flag`, `congestion_surcharge` and `Airport_fee` (the same count as
  `payment_type = 0`); 37,448 negative fares; 60,371 zero-distance trips; and two zone names
  shared by several IDs ("Corona" is 56 and 57; the Governor's/Ellis/Liberty Island name is 103,
  104 and 105), so grouping by zone name merges different zones.

## D3. Model and settings
- **Chose:** `claude-haiku-5-5` on the Anthropic API (promotional credit). Settings: adaptive
  thinking with `display: "summarized"`, effort `medium`, `max_tokens` 16000, request timeout
  60 s, `max_retries` 0. Fallback: `claude-sonnet-5-5`, only if Haiku can't reach the outcome,
  and that switch gets its own entry here.
- **Rejected:** free tiers (Gemini, Groq): daily request caps would ration our eval re-runs,
  and their data terms differ; a local model through Ollama: this laptop has no discrete GPU
  (Ryzen 5 5500U, integrated graphics), so runs would be slow; Sonnet or Opus as the default:
  20x to 40x Haiku's input price before we have shown the task needs them.
- **Why:** Haiku 5.5 is the cheapest current model: $0.10 / $0.50 per million input / output
  tokens at list price (Sonnet 5.5: $2 / $10). On settings: Haiku 5.5 rejects non-default
  `temperature`, `top_p` and `top_k` with HTTP 400, and SDK 2.x sends API version 2026-10-21,
  which drops them for every model. So **runs are not deterministic**, and we tell real bugs
  from randomness by re-running. `display: "summarized"` costs nothing extra and puts a
  readable summary of the model's reasoning into the trace. Effort `medium` is Haiku 5.5's
  default; we set it explicitly so each trace records it. `max_retries` 0 means the SDK never
  retries silently, which would also hide the time it cost. Our own code retries only HTTP 429
  (my decision): up to 4 times, waiting the server's `retry-after` or 2^n s plus up to 1 s of
  jitter, and every wait is a `retry` event in the trace. Any other API error (529 included)
  ends the run with an `error` event; if the logs show those, that is evidence for Phase 2.

## D4. Framework: none
- **Chose:** a hand-written loop over the Messages API (`anthropic` 2.16.0).
- **Rejected:** the SDK's Tool Runner (beta; it runs the loop for us, so per-step timing and
  errors are harder to log); LangGraph (a graph framework for a two-stage flow, with tracing
  through its callbacks); Claude Managed Agents (Anthropic hosts the loop and the sandbox, so
  our data and trace would live there); Claude Agent SDK (a coding-agent harness with file and
  shell tools we must not hand to a data agent).
- **Why:** the brief grades the logs, so every model call and tool call should pass through
  code we wrote and can trace line by line.

## D5. Classic tool calling vs. code mode
- **Chose:** SQL *is* our code mode. The model gets two tools, `run_sql(sql)` and
  `submit_answer(status, sql, answer)`, and writes whole queries that join, filter and
  aggregate in one go. Only the small result (at most 50 rows) comes back into its context.
- **Rejected:** (a) many small tools (list tables, describe, sample, filter, aggregate): more
  round trips, and every intermediate result passes through the model; (b) Cloudflare-style
  code mode, with model-written Python or TypeScript in a sandbox: for questions over tables,
  SQL already is that program, and a real Python sandbox (no network, no secrets, limits on
  CPU, memory and time) is a project of its own; (c) MCP: a process boundary with no benefit
  for one local tool; (d) a vector database or RAG: two tables whose schema fits in the
  prompt, and no free text to search.
- **Why:** it keeps intermediate data out of the model (privacy and tokens), and each tool
  call in the trace is one SQL statement with its result. Cloudflare's Code Mode post argues
  for code over tool calls but publishes no measurements; if our logs ever point here, we
  measure rather than cite.

## D6. The SQL sandbox
- **Chose:** five layers, each checked on DuckDB 2.0.1 before any agent code was written:
  1. the database opens `read_only`: `CREATE TABLE` fails ("attached in read-only mode");
  2. `enable_external_access = false`: `read_csv` on a local file, `COPY ... TO` and
     `INSTALL httpfs` all fail with "file system operations are disabled by configuration";
  3. `lock_configuration = true`: `SET threads=1` and `SET enable_external_access=true` fail
     ("the configuration has been locked");
  4. a statement check with DuckDB's own parser (`extract_statements`): exactly one statement,
     of type SELECT. `DESCRIBE`, `SHOW` and `SUMMARIZE` parse as SELECT; `INSERT`, `PRAGMA`
     and `EXPLAIN` do not. The check is needed because `CREATE TEMP TABLE` still succeeds on a
     read-only database;
  5. a 10 s timeout through `interrupt()` (the probe query stopped after 0.51 s and the
     connection kept working) and at most 50 rows returned to the model, with a `truncated`
     flag.
- **Rejected:** Python `exec` (not a sandbox); regex checks on the SQL text (easy to fool;
  DuckDB's parser decides what the statement is); a separate process per query (stronger
  isolation, but slower and more code than our time allows).
- **Why:** defence in depth. Any one layer can have a gap; the probe shows each one catching
  something.

## D7. Retrieval design
- **Chose:** the system prompt (`prompts.py`) carries four things: (1) the schema, read from
  DuckDB when the agent starts (`DESCRIBE` plus row counts); (2) what the code columns mean,
  from the TLC's "Data Dictionary – Yellow Taxi Trip Records" (March 18, 2025); (3) the
  measured facts from our profile run (out-of-month pickups, nulls, negative fares, shared zone
  names); (4) a few working rules: apply only the filters the question asks for, filter a
  named period on `tpep_pickup_datetime`, group zones by `LocationID`, decline instead of
  guessing. After that, the model retrieves only through SQL, at most 50 rows per query.
- **Rejected:** letting the model discover the schema with its own queries (an extra round
  trip on every run); sending sample rows up front (data the question doesn't need); RAG over
  documentation (the dictionary is short); leaving the profile facts out (we measured them
  before writing any agent code, and leaving out what we know would make Phase 1 worse on
  purpose); cleaning rules in the prompt (D2: questions state their own filters).
- **Why:** the schema can't drift from the data, and the model sees column names, code
  meanings and facts about the data, never rows it didn't ask for. The prompt is 5,034
  characters (version `p1-cde933a8`); the plan call of each of the first three runs sent
  2,182 to 2,191 input tokens.

## D8. Trace format
- **Chose:** one JSONL file per run (`traces/<run_id>.jsonl`), one event per line, appended and
  flushed as it happens, with the closing `run_end` line written in a `finally` block. Tool
  outputs over 2,000 characters are cut in the trace, with their size and SHA-256, and saved in
  full beside it (`traces/<run_id>/`).
- **Rejected:** one JSON file written at the end (a crash loses the whole log, and crashed runs
  are the ones Phase 2 needs); SQLite (harder for a stranger to open); OpenTelemetry or
  LangSmith (needs a backend, and data would leave the machine).
- **Why:** anyone can read it with a text editor or `show`, `analyze` can total it, and a crash
  still leaves every step up to the crash.

## D9. Secrets and personal data
- **Chose:** the API key lives in `.env` (gitignored), is read with python-dotenv and passed
  straight to the client. It is never put in the shell or a log, and the trace writer replaces
  its value if it ever appears. Emails, phone numbers and key-like strings are removed from the
  question before the model or the trace sees it.
- **Rejected:** exporting the key in the shell (it leaks into history and child processes);
  detecting names (needs an NER model; listed as a limitation).
- **Why:** the taxi data itself holds no personal data, so the realistic leak paths are the
  question and the key. Results sent to the model and every trace line pass through the same
  redaction. The model sees at most 50 rows per query; the final rows (up to 1,000) come from
  the host's re-run and never go to the model. A scan of all 8 trace files after the first
  runs found the key, or any `sk-ant-` string, in none of them.
- **What Anthropic keeps** (their pages, read 2026-12-03): the Commercial Terms (effective
  June 17, 2025) say "Anthropic may not train models on Customer Content from Services". The
  Privacy Center says API inputs and outputs are deleted from their backend within 30 days,
  except for the Files API, a zero-data-retention agreement, Usage Policy enforcement (flagged
  inputs and outputs are kept up to 2 years) or legal requirements ("How long do you store my
  organization's data?", updated July 1, 2026). It also says commercial inputs and outputs are
  not used for training by default unless reported as feedback ("Is my data used for model
  training?", August 18, 2026). Zero data retention exists per organization, subject to
  Anthropic's approval; we don't have it.

## D10. Concurrency (eval only)
- **Chose:** `asyncio` with a semaphore that caps concurrent runs. Each run executes in its own
  thread (`asyncio.to_thread`) with its own DuckDB cursor and its own trace file.
- **Must not run in parallel:** the steps of one run (each query depends on the last result);
  two writers on one trace file; `setup` and any run (setup replaces the database file).
- **Cap: 5 concurrent runs** (my decision). Our organization's Haiku 5.5 limits are 10,000
  requests, 5M input tokens and 1M output tokens per minute (Anthropic console, 2026-12-03),
  and each of the first three runs made 3 model calls of under 4K input tokens, so rate limits
  don't set the cap. Five keeps the cost of a suite run predictable and the interleaved runs
  readable, and is simple to explain. 429s are retried with back-off and logged (D3).
- **Numbers:** pending the first eval run.

## D11. The plan step
- **Chose:** one model call with no tools that asks for a short numbered plan, written to the
  trace as a `plan` event. The plan goes back into the conversation as plain text, and the act
  loop starts with the tools.
- **Rejected:** (a) asking for the plan in the same turn as the first tool call: one call
  fewer, but the plan becomes optional for the model, and the brief asks for an explicit plan;
  (b) a `make_plan` tool whose only job is text; (c) passing the plan turn back with its
  thinking block: the API refused that with HTTP 400 ("The `tools` list differs from the one
  this block was created with") on our first real run, trace `20261203T160157Z-1106`; (d)
  offering the tools during the plan call so the thinking block stays valid: untested here, and
  every plan call would carry the tool definitions for nothing; (e) the beta
  `thinking-binding-controls` header: a beta feature for a problem we can avoid without it.
- **Why:** every trace shows the plan as its own step. Its cost is measured: the plan call
  took 4.05 s, 5.00 s and 4.43 s on the first three runs, 40% to 52% of their wall time. If
  `analyze` shows the same across the suite, that is a Phase 2 candidate.

## D12. How a run ends, and what fails it
- **Chose:** the model must call `submit_answer` once. For `answered`, the host re-runs the
  submitted SQL itself (at most 1,000 rows) and returns those rows, so the rows always match the
  SQL. If that re-run fails or returns more than 1,000 rows, the model gets the error as a tool
  result and can fix it. A run fails loudly (outcome `error`, an `error` event, exit code 1, no
  answer printed) when the model ends its turn without `submit_answer`, when 12 model calls pass
  without an accepted answer, when the model refuses or hits `max_tokens`, or when the API fails
  (other than 429, D3).
- **Rejected:** taking the model's own rows or sentence as the result (it can misreport them);
  cutting a large result to 1,000 rows without saying so (a partial result shown as complete);
  nudging the model with "please call submit_answer" when it stops early (a guard the logs
  haven't asked for).
- **Why:** the outcome promises the SQL that produced the answer, so the host, not the model,
  decides what that SQL returns; and every failure shows in the trace and the exit code.

## D13. How the eval checks a run
- **Chose:** 29 hand-written cases (`evals/cases.toml`), each with reference SQL run straight in
  DuckDB, and a matcher that compares result values, not SQL text or wording (README rules).
  Cases are tagged with whether their quirk is stated in the prompt, and 9 of them touch
  messiness the prompt never mentions, taken from a second profiling pass
  (`docs/data_quirks.txt`). The suite runs 3 times (`--repeat 3`), because Haiku 5.5 takes no
  `temperature`: a case that fails 3/3 is a candidate bug, 1/3 may be chance. `eval` refuses
  to run on a dirty working tree, so every trace's git SHA is exact.
- **Rejected:** an LLM judge (non-deterministic, costs a call per check, and grades wording);
  comparing the agent's SQL with the reference SQL (many correct queries exist); expected
  numbers typed into the file instead of reference SQL (the SQL documents the reading and can
  be re-run by anyone); a plain "precision the agent reported" rule without a cap (an answer
  rounded to 0 would have matched 0.38, so the tolerance is capped at 1% of the reference);
  more threads or processes than the semaphore allows (D10).
- **Why:** the brief wants an outcome that is checked automatically against ground truth, and
  the matcher's rules are pure functions with unit tests (`tests/test_matcher.py`), so a
  failure can be traced to the agent and not to the checker.

## D14. The submit_answer contract (the stage 6 fix)
- **Chose:** state the contract where the model uses it. The `submit_answer` description and its
  new `sql` field description say the query's result is exactly the answer (no breakdown,
  runner-ups or records behind a value) and that such context goes in `answer`; the rule in the
  system prompt says the same (prompt p2, `ac77d48`). Proven with a live regression test (typ06
  ×3: red 0/3, then green 3/3) and re-runs, against a pass bar set before the fix ran.
- **Rejected:** loosening the matcher for top-1 questions (it changes the checker after seeing
  results); having the host keep only the first row (a silent rewrite of the agent's answer,
  driven by a guess about the English, and blind to edg08, which is not a ranking question); a
  separate `context_sql` field (more moving parts, about 30 minutes more); a host check against
  an `answer_rows` count the model declares (silent whenever the model believes the breakdown is
  the answer).
- **Why:** the traces put the cause in the wording (DEBUG_JOURNAL.md, problem 1). Changing only
  the wording made the fix a clean experiment: typ06 0/8 → 5/5, edg08 2/8 → 5/5, whole suite
  80/87 → 85/87, no case lost a pass. The regression test calls the API, so it is skipped unless
  `TAXI_LIVE=1`; plain `pytest` stays offline and free.
