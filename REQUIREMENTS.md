# Requirements checklist

Every graded requirement in the brief, with the proof a reviewer will see. Ticked only when the
proof exists.

## Phase 1: the agent
- [x] **A1** Retrieves data (files, via SQL) and builds its output from what it retrieved. *Proof:* trace shows tool results feeding the answer (run `20261203T160321Z-79d0`: the LIMIT 8 query at seq 5 is where the answer's "no tie at fifth place" comes from).
- [x] **A2** Outcome stated in one sentence before building. *Proof:* README is the first commit (`67c88b3`), before any code.
- [x] **A3** The outcome is checkable. *Proof:* match rules in README (`matcher.py`, unit-tested in `tests/test_matcher.py`); `eval` checked 87 runs against hand-written reference SQL (`eval-20261203T163544Z`).
- [x] **A4** End to end: input -> retrieval -> reasoning -> output, in one command (`taxi-agent ask`).
- [ ] **A5** Reaches the outcome. *Proof:* Phase 1 pass rate, video. (Phase 1 pass rate: 80 of 87 runs in `eval-20261203T163544Z` at `v1-phase1`; video pending.)

## Phase 1: a log for every run that a stranger could follow
- [ ] **L1** One log per run, including crashes, timeouts and rate limits. Crash: trace `20261203T160157Z-1106` ends with `error` + `run_end`. SQL timeout: the heavy question (lrg03) hit the 10 s limit once in its 3 runs, trace `20261203T163816Z-c3b8` seq 6 (`run_sql`, `SqlTimeout`, 10,157 ms); the run continued (seq 7-12) and passed. Model API timeout: trace `20261203T163728Z-446c` is `run_start`, `error` (`APITimeoutError`), `run_end` after 60.0 s. Rate limits: no 429 in the 87 eval runs at concurrency 5, so the retry path has no real trace yet.
- [x] **L2** the input (`run_start.input`, after redaction)
- [x] **L3** the plan (`plan` event)
- [x] **L4** each tool call with its input and output (`tool_call`: SQL, rows, bytes, SHA-256, full copy when cut)
- [x] **L5** the final output (`final`: status, SQL, rows, answer)
- [x] **L6** the time and tokens it cost (`model_call` per call; `run_end` totals and cost)
- [x] **L7** a stranger can follow it (`show <run_id>`, schema in DESIGN.md)

## Phase 2
- [x] **P1** At least 20 varied inputs run and their logs read (target 25). (29 inputs x 3 repeats run at `v1-phase1`: `eval-20261203T163544Z`; logs read in stage 5, DEBUG_JOURNAL.md.)
- [x] **B1** A real bug the logs exposed, not planted (failing trace at tag `v1-phase1`): typ06 fails 8 of 8 runs, trace `20261203T163552Z-16c2` (DEBUG_JOURNAL.md, problem 1)
- [x] **B2** Trail: symptom (DEBUG_JOURNAL.md, problem 1)
- [x] **B3** Trail: hypotheses (H1-H5, mine first)
- [x] **B4** Trail: log lines that confirmed or ruled out each one (plus 5 re-runs: `eval-20261203T180723Z`)
- [x] **B5** Trail: the fix (prompt p2, `ac77d48`; DEBUG_JOURNAL.md "Chosen fix" and "Result")
- [x] **B6** Trail: fixes considered and rejected, and why this one (fixes B-E with trade-offs; DECISIONS D14)
- [x] **F1** One feature the logs argue for, measured before and after on the same suite (prompt caching, `7fb82a4`: `analyze` showed act calls at 67% of cost and 78.7% of input tokens; whole suite x3 $0.1577 → $0.0925, 85/87 → 86/87; DECISIONS D15)
- [ ] **F2** The doc names the log evidence behind it

## Video (under 4:00, screen and voice)
- [ ] **V1** Under 4:00, with voice
- [ ] **V2** Phase 1 agent reaching its outcome
- [ ] **V3** The bug before and after the fix
- [ ] **V4** The feature working

## Google Doc (at most 4 pages)
- [ ] **D1** At most 4 pages (checked by exporting to PDF), reads as a thought process
- [ ] **D2** Privacy: what data the model sees
- [ ] **D3** Privacy: what the logs keep
- [ ] **D4** Privacy: what never leaves the machine
- [ ] **D5** Concurrency: what runs in parallel, what must not
- [ ] **D6** The debug process
- [ ] **D7** Model: chose / rejected / why
- [ ] **D8** Tools: chose / rejected / why
- [ ] **D9** Retrieval design: chose / rejected / why
- [ ] **D10** Error handling: chose / rejected / why
- [ ] **D11** Tests: chose / rejected / why
- [ ] **D12** Where a coding assistant was used and what it got wrong

## Repository and rules
- [x] **R1** README runs it in three commands (checked on a fresh clone, 2026-12-04, cloned from the local repo at `a4e5458`: `setup` downloaded 49,961,641 + 12,331 bytes whose SHA-256 match the traces and built the database in 21 s; `ask` answered the README's question in 12.8 s (run `20261203T191516Z-b1e4`), and its five zones and counts match my own SQL; 93 offline tests pass in the clone. Re-check the clone URL from GitHub after the push.)
- [x] History scanned before the first push (2026-12-04, 20 commits, 61 paths ever committed, plus commit and tag messages): no `.env`, `CLAUDE.local.md`, PDFs, data or traces ever committed; no API keys (the only `sk-ant-` string is a 29-character fake in `tests/test_redact.py`); no university email, personal name or local paths; the only email-like strings are test fixtures and the `Co-Authored-By` address. Commit metadata was reviewed too; I chose to keep it unchanged.
- [ ] **R2** The work is my own: I can explain every line (STUDY.md)
- [ ] **R3** Retrieved data treated as if it belonged to a customer

## Our own bar (not graded by name)
- [x] `show` reads like EXPLAIN ANALYZE
- [x] `eval` prints pass/fail, time, tokens, and p50/p95
- [x] `analyze` totals failure rate by category, time and tokens by step, repeated tool calls, error types
- [x] Tags `v1-phase1` and `v2-phase2` (`v1-phase1` on `7654ba1`; `v2-phase2` on the commit that records the caching result, code as at `7fb82a4`)
- [x] Regression test red, then green (`tests/test_regression_live.py`: 0/3 at `fa05561`, 3/3 at `ac77d48`)
- [x] Sample traces in `examples/` with personal data removed (8 traces: a clean success, the failing run `16c2`, the fixed run `9f87`, and every other trace the write-up cites; scanned, nothing to remove; `examples/README.md`)
- [ ] Private-window check of every submitted link

## Scope cuts (2026-12-03, four-hour deadline)
- Dropped: a second git worktree for the video (use `git checkout v1-phase1`).
- Dropped: a replayable model client, unless it takes under 10 minutes; the regression test
  targets deterministic code where possible.
- Never cut: no planted bugs, no invented numbers, an honest AI_USAGE.md.
