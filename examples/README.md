# Example traces

Real traces, copied unchanged from `traces/` (which is gitignored): every trace the write-up cites,
plus one clean success. Each `<run_id>.jsonl` has a folder beside it holding the system prompt sent
and any tool output too long to keep inline. Before committing them I scanned every file here for
API keys, email addresses, phone numbers, names and local paths, and found none, so nothing was
removed.

Read one like `EXPLAIN ANALYZE`:

```
uv run taxi-agent show examples/20261203T163552Z-16c2.jsonl
```

| trace | what it shows | agent code (git) | cited in |
|---|---|---|---|
| `20261203T163544Z-d2ac` | A clean Phase 1 success. typ01, "How many trips were there in January 2024?", answers 2,964,606 (18 pickups in the file fall outside January). | `7654ba1` (`v1-phase1`) | video, segment 2 |
| `20261203T163552Z-16c2` | The bug. typ06 submits the 8-row borough breakdown instead of the answer row. | `7654ba1` | write-up §5; DEBUG_JOURNAL.md, problem 1 |
| `20261203T163745Z-5a9f` | H1's plan half killed: the plan says "keeping the top row", and the run still submits 8 rows. | `7654ba1` | write-up §5 |
| `20261203T181715Z-2e24` | H3 refined: a red regression-test run that filters out Unknown and N/A and still submits 6 rows. | `fa05561` (v1 agent code + the test) | write-up §5 |
| `20261203T181821Z-9f87` | The fix: typ06 submits one row (`LIMIT 1`) and puts the runners-up in the sentence. | `ac77d48` | write-up §5 |
| `20261203T163816Z-c3b8` | The sandbox's 10 s SQL timeout firing (`SqlTimeout`), then the run recovering and passing. | `7654ba1` | write-up §2 |
| `20261203T182534Z-5c45` | Prompt caching: every model call reads the static prefix from the cache (7,997 tokens over 3 calls). | `7fb82a4` | write-up §6 |
| `20261203T160157Z-1106` | The first real run, failing loudly with HTTP 400 (Claude's thinking-block mistake). | `0eb7e5c`, uncommitted changes | write-up §7; AI_USAGE.md |
