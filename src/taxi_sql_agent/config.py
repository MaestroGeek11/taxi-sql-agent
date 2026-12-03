"""Settings, paths and limits in one place, so every trace can record exactly what ran."""

from __future__ import annotations

from pathlib import Path

# src/taxi_sql_agent/config.py -> repo root. uv installs this project in editable mode,
# so ROOT is the checkout, not site-packages.
ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "taxi.duckdb"
MANIFEST_PATH = DATA_DIR / "manifest.json"
TRACES_DIR = ROOT / "traces"
ENV_PATH = ROOT / ".env"

# NYC TLC public trip records. Both URLs answered HTTP 200 on 2026-12-03.
DATA_FILES = {
    "trips": {
        "url": "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet",
        "file": "yellow_tripdata_2024-01.parquet",
    },
    "zones": {
        "url": "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv",
        "file": "taxi_zone_lookup.csv",
    },
}

# --- model (see DECISIONS.md D3) ------------------------------------------------
MODEL = "claude-haiku-5-5"
FALLBACK_MODEL = "claude-sonnet-5-5"  # only if Haiku can't reach the outcome
MAX_TOKENS = 16000  # per response; thinking tokens count toward it
EFFORT = "medium"  # Haiku 5.5's default, set explicitly so traces record it
THINKING = {"type": "adaptive", "display": "summarized"}  # readable reasoning summary
# Prompt caching (D15): a cache_control marker on the system block caches the static prefix,
# tools + system (2,970 tokens on act calls, 2,191 on the plan call; Haiku 5.5's minimum is 512).
# 5-minute TTL: writes cost 1.25x input, reads 0.1x (PRICES below).
PROMPT_CACHE = True
API_TIMEOUT_S = 60.0
API_MAX_RETRIES = 0  # every API failure must show up in the trace, not be retried silently
RATE_LIMIT_RETRIES = 4  # HTTP 429 only: back off, write a `retry` event, try again; then fail

# List prices, USD per million tokens (claude-api reference table, cached 2026-11-03).
# Haiku 5.5's price holds for prompts up to 100K tokens; ours are far smaller.
# Cache prices follow the reference: writes ~1.25x input, reads ~0.1x (Sonnet 5.5: $0.10).
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
}

# --- agent and sandbox limits (DECISIONS.md D6) ---------------------------------------
MAX_MODEL_CALLS = 12  # per run, plan included; reaching it fails the run loudly
SQL_TIMEOUT_S = 10.0  # per query, enforced with DuckDB's interrupt()
MAX_ROWS_TO_MODEL = 50  # rows the model sees per query; more sets truncated=true
MAX_FINAL_ROWS = 1000  # an answer bigger than this is an error, never a silent cut
DUCKDB_MEMORY_LIMIT = "2GB"

# --- trace (DECISIONS.md D8) ---------------------------------------------------------
INLINE_OUTPUT_MAX_CHARS = 2000  # longer outputs are cut in the trace; full copy saved beside it

# --- eval (DECISIONS.md D10, D13) ----------------------------------------------------------
CASES_PATH = ROOT / "evals" / "cases.toml"
RESULTS_DIR = ROOT / "evals" / "results"  # one JSONL of verdicts per eval (gitignored)
EVAL_CONCURRENCY = 5  # runs in flight at once
