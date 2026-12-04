# AI usage

I used Claude Code (model: Claude Opus 5.5) as a pair programmer. This file records where I
used it and every mistake of its that was caught. It feeds the "coding assistant" section of
the doc.

## Where I used it

| date | stage | what Claude did | what I decided or did |
|---|---|---|---|
| 2026-12-03 | 0 Requirements | Turned the brief into REQUIREMENTS.md; checked my machine's toolchain | Scope cuts for a four-hour deadline |
| 2026-12-03 | 1-2 Design | Drafted the outcome sentence, DESIGN.md and DECISIONS.md; probed DuckDB 2.0.1 and anthropic 2.16.0 to confirm sandbox and API behaviour before writing code | Chose the agent idea, the model, and "SQL is our code mode" |
| 2026-12-03 | 2 Skeleton | Wrote config.py, data.py and the first CLI command | |
| 2026-12-03 | 3 Build | Wrote the sandbox, redaction, trace writer and their 39 unit tests; extracted the TLC data dictionary from its PDF; wrote the prompts, model client, agent loop, `ask` and `show`; ran three questions and checked two answers against my own SQL | Eval concurrency 5; retry and log 429s; nothing else retried |
| 2026-12-03 | 4 Eval | Ran a second profiling pass; drafted the 29 cases and their reference SQL; wrote the matcher, its tests, `eval`, `cases` and `analyze` | The additions: tag cases by quirk-in-prompt with at least 8 untold quirks, 2-3 honestly ambiguous cases with stated readings, one heavy query, top-N ties, `--repeat`, refuse a dirty tree |
| 2026-12-03 | 5-6 Debug and fix | Checked my hypotheses against the trace lines, ran the re-runs, added its own hypotheses, drafted DEBUG_JOURNAL.md, wrote the live regression test and fix A | I read the traces first and wrote H1 and H2; I chose fix A and the pass bar before the fix ran |
| 2026-12-03 | 7 Feature | Checked Haiku 5.5's minimum cacheable prefix and cache prices in Anthropic's current docs, measured our prefix with `count_tokens`, wrote the caching change, the cache columns in `show` and `analyze` and their tests, ran the before/after suites and drafted D15 | I chose prompt caching from the `analyze` numbers and rejected caching repeated SQL and merging the plan into act, each with its number; I set the rule "if cache reads stay 0, stop; don't pad the prompt" |

## What it got wrong

| date | mistake | who caught it, how | fix |
|---|---|---|---|
| 2026-12-03 | Ran `uv init`, which copied my git author email into `pyproject.toml`; that file would have been public | Claude, reading the generated file before the first code commit | Removed the email before committing |
| 2026-12-03 | `setup` asked for the API key with `getpass` whenever `sys.stdin.isatty()` was true. On Windows the NUL device also reports a TTY, so in a non-interactive shell `setup` finished its work and then waited forever; about 10 minutes lost. Print output was block-buffered, so the log showed nothing after the build | Claude: data files and `manifest.json` were stamped 20:08 (work done), the process list showed `taxi-agent.exe setup` still alive, `.env` was missing (so the prompt path ran), and `python -c "print(sys.stdin.isatty())" < /dev/null` printed `True` | Prompt only when stdin and stdout are both terminals; line-buffer stdout and stderr |
| 2026-12-03 | Wrote the plan step as a call without tools, then passed its whole response, thinking block included, back into the act calls, which offer tools. It assumed the tools could change between calls; the API refuses that: HTTP 400, "The `tools` list differs from the one this block was created with" | The first real run failed loudly: trace `20261203T160157Z-1106`, `error` event at seq 4, request `req_011Chf5CYAyLRicSsJjPYhwg` | Pass the plan back as text only (DECISIONS D11); the next run answered |
| 2026-12-03 | Wrote the `submit_answer` tool description saying the host "gives its rows (at most 1000) to the user". It left the "exactly the rows that answer the question" rule only in the system prompt and gave the `sql` field no description. The model treated a breakdown that *contains* the answer as the answer query: typ06 failed 8 of 8 runs, edg08 6 of 8, while every answer sentence was right | I found the failure reading trace `20261203T163552Z-16c2` in stage 5; Claude's hypothesis H3 named the wording; changing only the wording confirmed it (DEBUG_JOURNAL.md, problem 1) | Rewrote the contract (prompt p2, `ac77d48`): typ06 0/8 → 5/5 and 3/3, whole suite 80/87 → 85/87 |
| 2026-12-04 | Estimated the write-up at 3.6 pages by rendering its Markdown in a browser styled to look like Google Docs (commit `f170d99`). Pasted into Google Docs with Paste from Markdown, it came to 6 pages | I did, pasting it into Google Docs | The cause isn't confirmed. Re-calibrated, the browser model reaches 5.8 pages only if Docs keeps the source's hard line breaks and applies "1.15" spacing to Arial's own line height. Cut the doc and joined each paragraph onto one line (`541aab8`); the PDF export is the only real check |
