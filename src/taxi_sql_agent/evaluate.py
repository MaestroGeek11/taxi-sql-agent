"""`taxi-agent eval` and `taxi-agent cases` (stage 4).

`eval` runs every case in evals/cases.toml through the agent and checks each answer against the
case's hand-written reference SQL with matcher.py (README "How a run is checked"). It refuses to
run on a dirty working tree, so the git SHA in every trace is exactly the code that ran.

Concurrency (DECISIONS D10): an asyncio.Semaphore caps the runs in flight. The agent is
synchronous code (HTTP calls, DuckDB), so each run executes in a worker thread through
asyncio.to_thread. A run takes the semaphore before its thread starts, so at most `concurrency`
runs exist at once; the rest wait in the event loop.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import threading
import time
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from . import config
from .matcher import Verdict, check_case
from .sandbox import Sandbox, SqlRejected, SqlTimeout, open_database

CATEGORIES = ("typical", "edge", "large", "ambiguous", "malformed", "adversarial")
QUIRK_TAGS = ("facts", "dictionary", "no", "n/a")


@dataclass
class Case:
    id: str
    category: str
    question: str
    references: list[dict] = field(default_factory=list)
    expect: str = "answer"
    ordered: bool = False
    top_n: int | None = None
    rank_by: str | None = None
    quirk: str = ""
    quirk_in_prompt: str = "n/a"


def load_cases(path: Path = config.CASES_PATH) -> list[Case]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for raw in data.get("case", []):
        case = Case(
            id=raw["id"], category=raw["category"], question=raw["question"],
            references=raw.get("reference", []), expect=raw.get("expect", "answer"),
            ordered=raw.get("ordered", False), top_n=raw.get("top_n"), rank_by=raw.get("rank_by"),
            quirk=raw.get("quirk", ""), quirk_in_prompt=raw.get("quirk_in_prompt", "n/a"),
        )
        problems = []
        if any(c.id == case.id for c in cases):
            problems.append("duplicate id")
        if case.category not in CATEGORIES:
            problems.append(f"unknown category {case.category!r}")
        if case.quirk_in_prompt not in QUIRK_TAGS:
            problems.append(f"quirk_in_prompt must be one of {QUIRK_TAGS}")
        if case.expect not in ("answer", "cannot_answer"):
            problems.append("expect must be 'answer' or 'cannot_answer'")
        if case.expect == "answer" and not case.references:
            problems.append("an answerable case needs reference SQL")
        if case.expect == "cannot_answer" and case.references:
            problems.append("a decline case has no reference SQL")
        if any(not ref.get("sql") or not ref.get("interpretation") for ref in case.references):
            problems.append("every reference needs sql and interpretation")
        if (case.top_n is None) != (case.rank_by is None):
            problems.append("top_n and rank_by go together")
        if problems:
            raise ValueError(f"{path.name}, case {case.id}: " + "; ".join(problems))
        cases.append(case)
    return cases


References = dict[str, list[tuple[list[str], list[tuple]]]]


def compute_references(con: duckdb.DuckDBPyConnection, cases: list[Case]) -> References:
    """Run every reference query once, straight in DuckDB: no agent and no model involved."""
    out: References = {}
    for case in cases:
        results = []
        for ref in case.references:
            cursor = con.cursor()
            try:
                cursor.execute(ref["sql"])
                columns = [d[0] for d in cursor.description]
                results.append((columns, cursor.fetchall()))
            finally:
                cursor.close()
            if case.rank_by is not None and case.rank_by not in columns:
                raise ValueError(f"case {case.id}: a reference has no column {case.rank_by!r} to rank by")
        out[case.id] = results
    return out


class Checker:
    """Re-runs the agent's final SQL on its own read-only connection and compares the result."""

    def __init__(self, con: duckdb.DuckDBPyConnection, references: References):
        self.con = con
        self.references = references
        self._lock = threading.Lock()

    def check(self, case: Case, result) -> Verdict:
        columns, rows = [], []
        if result.outcome == "answered":
            with self._lock:  # the connection is shared by the checks running in parallel
                sandbox = Sandbox(self.con)
            try:
                rerun = sandbox.run(result.sql, max_rows=config.MAX_FINAL_ROWS)
            except (SqlRejected, SqlTimeout, duckdb.Error) as exc:
                return Verdict(False, f"re-running the agent's SQL failed: {type(exc).__name__}: {exc}")
            finally:
                sandbox.close()
            if rerun.truncated:
                return Verdict(False, f"the agent's SQL returns more than {config.MAX_FINAL_ROWS} rows")
            columns, rows = rerun.columns, rerun.rows
        return check_case(case.expect, result.outcome, columns, rows, self.references[case.id],
                          ordered=case.ordered, top_n=case.top_n, rank_by=case.rank_by)


def percentile(values, p: float):
    """Nearest-rank percentile: the smallest value with at least p% of all values at or below it."""
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    return ordered[max(1, math.ceil(p / 100 * len(ordered))) - 1]


def _one_line(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 3] + "..."


def _run_line(record: dict, question: str) -> str:
    line = (f"{'PASS' if record['passed'] else 'FAIL'}  {record['case_id']}  {record['category']:<11} "
            f"#{record['repeat']}  {record['outcome']:<13} {record['wall_ms'] / 1000:5.1f} s "
            f"{record['tokens']:>7,} tok  {_one_line(question, 58)}")
    if not record["passed"]:
        line += f"\n      matcher: {record['reason']}"
    return line


async def _run_all(agent, checker: Checker, cases: list[Case], repeat: int, concurrency: int,
                   meta: dict, out) -> list[dict]:
    semaphore = asyncio.Semaphore(concurrency)
    records: list[dict] = []

    async def one(case: Case, repeat_no: int) -> None:
        async with semaphore:
            result = await asyncio.to_thread(agent.run, case.question, case.id, case.category)
            verdict = await asyncio.to_thread(checker.check, case, result)
        totals = result.totals
        record = {
            **meta,
            "case_id": case.id,
            "category": case.category,
            "quirk_in_prompt": case.quirk_in_prompt,
            "repeat": repeat_no,
            "run_id": result.run_id,
            "trace": Path(os.path.relpath(result.trace_path, config.ROOT)).as_posix(),
            "outcome": result.outcome,
            "passed": verdict.passed,
            "reason": verdict.reason,
            "matched_reference": (None if verdict.reference is None
                                  else case.references[verdict.reference]["interpretation"]),
            "wall_ms": result.wall_ms,
            "model_calls": totals.model_calls,
            "sql_calls": result.sql_calls,
            "input_tokens": totals.input_tokens + totals.cache_read_tokens + totals.cache_write_tokens,
            "output_tokens": totals.output_tokens,
            "tokens": totals.tokens,
            "cost_usd": round(totals.cost_usd, 6),
            "error": result.error,
        }
        # Only the event-loop thread writes and prints, so lines never interleave.
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        out.flush()
        records.append(record)
        print(_run_line(record, case.question))

    await asyncio.gather(*(one(case, r) for r in range(1, repeat + 1) for case in cases))
    return records


def summarize(records: list[dict], cases: list[Case], meta: dict, repeat: int, concurrency: int,
              wall_s: float) -> str:
    n = len(records)
    passed = sum(r["passed"] for r in records)
    times = [r["wall_ms"] / 1000 for r in records]
    tokens = [r["tokens"] for r in records]

    def rate(group: list[dict]) -> str:
        return f"{sum(r['passed'] for r in group)}/{len(group)}"

    def split(key: str, values) -> str:
        return "   ".join(f"{v} {rate([r for r in records if r[key] == v])}"
                          for v in values if any(r[key] == v for r in records))

    lines = [
        "",
        f"eval {meta['eval_id']}   git {meta['git_sha'][:7]}   model {meta['model']}   prompt {meta['prompt_version']}",
        f"{n} runs = {len(cases)} cases x {repeat}   concurrency {concurrency}   wall {wall_s:.0f} s",
        f"pass rate        {passed}/{n} = {100 * passed / n:.1f}%",
        f"by category      {split('category', CATEGORIES)}",
        f"quirk in prompt  {split('quirk_in_prompt', QUIRK_TAGS)}",
        "outcomes         " + "   ".join(f"{k} {v}" for k, v in Counter(r["outcome"] for r in records).most_common()),
        f"time per run     p50 {percentile(times, 50):.1f} s   p95 {percentile(times, 95):.1f} s   max {max(times):.1f} s",
        f"tokens per run   p50 {percentile(tokens, 50):,}   p95 {percentile(tokens, 95):,}   max {max(tokens):,}",
        f"cost             ${sum(r['cost_usd'] for r in records):.4f} at list price",
        "",
        "per case          passes   quirk in prompt",
    ]
    for case in cases:
        group = [r for r in records if r["case_id"] == case.id]
        if group:
            lines.append(f"  {case.id}  {case.category:<11} {rate(group):>5}    {case.quirk_in_prompt}")
    return "\n".join(lines)


def run_eval(repeat: int = 1, concurrency: int = config.EVAL_CONCURRENCY, only: str | None = None) -> int:
    from .agent import Agent, git_info

    git = git_info()
    if git["dirty"] is None:
        print("error: could not read `git status`; eval records the commit of every run", file=sys.stderr)
        return 2
    if git["dirty"]:
        print("refusing to run: the working tree has uncommitted changes, so the git SHA in the "
              "traces would not be the code that ran. Commit first (`git status` lists them).",
              file=sys.stderr)
        return 2
    if repeat < 1 or concurrency < 1:
        print("error: --repeat and --concurrency must be at least 1", file=sys.stderr)
        return 2

    cases = load_cases()
    if only:
        wanted = [x.strip() for x in only.split(",") if x.strip()]
        unknown = sorted(set(wanted) - {c.id for c in cases})
        if unknown:
            print(f"error: unknown case ids: {', '.join(unknown)}", file=sys.stderr)
            return 2
        cases = [c for c in cases if c.id in wanted]

    agent = Agent()
    checker_con = open_database()  # the checker's own connection, never the agent's
    try:
        references = compute_references(checker_con, cases)
        checker = Checker(checker_con, references)
        eval_id = "eval-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        meta = {"eval_id": eval_id, "git_sha": git["sha"], "model": agent.model,
                "prompt_version": agent.prompt_version}
        config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        results_path = config.RESULTS_DIR / f"{eval_id}.jsonl"
        print(f"eval {eval_id}: {len(cases)} cases x {repeat}, at most {concurrency} at once; "
              f"verdicts -> {Path(os.path.relpath(results_path, config.ROOT)).as_posix()}")
        started = time.perf_counter()
        with results_path.open("w", encoding="utf-8") as out:
            records = asyncio.run(_run_all(agent, checker, cases, repeat, concurrency, meta, out))
        wall_s = time.perf_counter() - started
    finally:
        agent.close()
        checker_con.close()

    summary = summarize(records, cases, meta, repeat, concurrency, wall_s)
    print(summary)
    summary_path = config.RESULTS_DIR / f"{eval_id}-summary.txt"
    summary_path.write_text(summary.lstrip("\n") + "\n", encoding="utf-8")
    return 0


def show_cases() -> int:
    """Print every case and what each of its reference queries returns, for checking by hand."""
    cases = load_cases()
    con = open_database()
    try:
        references = compute_references(con, cases)
    finally:
        con.close()
    for case in cases:
        flags = (f"  top {case.top_n} by {case.rank_by}" if case.top_n else "") + ("  ordered" if case.ordered else "")
        print(f"{case.id}  {case.category}  quirk in prompt: {case.quirk_in_prompt}{flags}")
        print(f"  question: {_one_line(case.question, 200)}")
        if case.quirk:
            print(f"  quirk: {case.quirk}")
        if case.expect == "cannot_answer":
            print("  expect: cannot_answer")
        for ref, (columns, rows) in zip(case.references, references[case.id]):
            if case.rank_by:
                r = columns.index(case.rank_by)
                rows = sorted(rows, key=lambda row: (row[r] is None, -(row[r] or 0)))
            limit = (case.top_n + 2) if case.top_n else 6
            more = "" if len(rows) <= limit else f" ... ({len(rows)} rows in all)"
            print(f"  ref [{ref['interpretation']}]: {columns} {rows[:limit]}{more}")
        print()
    return 0
