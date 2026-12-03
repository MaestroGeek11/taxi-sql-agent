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
  default; we set it explicitly so each trace records it. `max_retries` 0 means a 429 or 529
  shows up in the trace instead of being retried silently by the SDK, which would also hide
  the time it cost.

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
- **Chose:** at the start of each run, read the schema from DuckDB itself, add a short
  hand-written data dictionary (what the code columns mean, from the TLC's published data
  dictionary), and put both in the system prompt. After that the model retrieves only through
  SQL.
- **Rejected:** letting the model discover the schema with its own queries (an extra round
  trip on every run); sending sample rows up front (data the question doesn't need); RAG over
  documentation (the dictionary is short).
- **Why:** the schema can't drift from the data, and the model sees column names and code
  meanings, never rows it didn't ask for.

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
  question and the key. (Anthropic's data-retention and training terms will be cited from
  their current pages in the doc, not stated from memory.)

## D10. Concurrency (eval only)
- **Chose:** `asyncio` with a semaphore that caps concurrent runs. Each run executes in its own
  thread (`asyncio.to_thread`) with its own DuckDB cursor and its own trace file.
- **Must not run in parallel:** the steps of one run (each query depends on the last result);
  two writers on one trace file; `setup` and any run (setup replaces the database file).
- **Numbers:** pending. The cap is set from measured requests per run and the account's rate
  limits.
