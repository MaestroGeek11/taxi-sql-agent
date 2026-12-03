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

## Privacy (D9)
- [ ] What the model sees, what the logs keep, what never leaves the machine.
- [ ] Anthropic's API data retention and training policy, from the cited pages.

## Concurrency (D10)
- [ ] asyncio + semaphore + `to_thread`; why one cursor per run; what must not run in parallel.
- [ ] p50 / p95: what they are and how they are computed.

## Phase 2
- [ ] The bug: symptom, hypotheses, log lines, fix, rejected fixes.
- [ ] The feature: the `analyze` numbers behind it, before and after.
