"""Command line: `taxi-agent setup | ask | show | eval | cases | analyze`."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import textwrap

from dotenv import dotenv_values

from . import config


def ensure_api_key() -> None:
    """Make sure .env holds ANTHROPIC_API_KEY; ask for it (hidden) only in a real terminal."""
    values = dotenv_values(config.ENV_PATH) if config.ENV_PATH.exists() else {}
    if values.get("ANTHROPIC_API_KEY"):
        print(".env has ANTHROPIC_API_KEY (value not shown)")
        return
    # Prompt only for a person at a terminal. stdin alone is not enough: on Windows the NUL
    # device reports isatty() == True, and getpass then waits forever for console input.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("No ANTHROPIC_API_KEY in .env: copy .env.example to .env and add your key.")
        return
    key = getpass.getpass("Anthropic API key (hidden, saved to .env, never logged): ").strip()
    if not key:
        print("No key entered: add it to .env before running `ask`.")
        return
    with config.ENV_PATH.open("a", encoding="utf-8") as env_file:
        env_file.write(f"\nANTHROPIC_API_KEY={key}\n")
    print("Saved to .env (gitignored).")


def cmd_setup(args: argparse.Namespace) -> int:
    from . import data

    manifest = data.setup(force=args.force)
    for name, info in manifest["files"].items():
        print(f"{name:6} {info['path']}  {info['bytes']:,} bytes  sha256 {info['sha256'][:12]}")
    for table, rows in manifest["tables"].items():
        print(f"table {table:6} {rows:,} rows")
    print(f"database {manifest['database']} ready in {manifest['seconds']} s")
    ensure_api_key()
    return 0


def format_table(columns: list[str], rows: list[list], limit: int = 20) -> str:
    cells = [[str(c) for c in columns]]
    cells += [["NULL" if v is None else str(v) for v in row] for row in rows[:limit]]
    widths = [max(len(r[i]) for r in cells) for i in range(len(columns))]
    lines = ["  " + "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in cells]
    lines.insert(1, "  " + "  ".join("-" * w for w in widths))
    if len(rows) > limit:
        lines.append(f"  ... {len(rows) - limit} more rows (all of them are in the trace)")
    return "\n".join(lines)


def cmd_ask(args: argparse.Namespace) -> int:
    from .agent import Agent
    from .llm import MissingApiKey

    try:
        agent = Agent(model=args.model)
    except (MissingApiKey, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        result = agent.run(args.question)
    finally:
        agent.close()

    t = result.totals
    print(f"run {result.run_id}   {result.outcome}   {result.wall_ms / 1000:.1f} s   "
          f"{t.model_calls} model calls   {result.sql_calls} SQL calls   "
          f"{t.tokens:,} tokens   ${t.cost_usd:.4f}")
    if result.outcome == "error":
        print(f"ERROR: {result.error}", file=sys.stderr)
        print("No answer: the run failed. The trace shows every step up to the failure.", file=sys.stderr)
    else:
        print(f"answer: {result.answer}")
        if result.sql:
            print("sql:\n" + textwrap.indent(result.sql, "  "))
        if result.columns:
            print(f"rows ({len(result.rows)}):\n" + format_table(result.columns, result.rows))
    print(f"trace: {os.path.relpath(result.trace_path)}   (uv run taxi-agent show {result.run_id})")
    return 1 if result.outcome == "error" else 0


def cmd_show(args: argparse.Namespace) -> int:
    from .show import find_trace, render
    from .trace import read_trace

    try:
        path = find_trace(args.run)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(render(read_trace(path)))
    print(f"\ntrace file: {os.path.relpath(path)}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evaluate import run_eval

    return run_eval(repeat=args.repeat, concurrency=args.concurrency, only=args.only)


def cmd_cases(args: argparse.Namespace) -> int:
    from .evaluate import show_cases

    return show_cases()


def cmd_analyze(args: argparse.Namespace) -> int:
    from .analyze import analyze

    try:
        print(analyze(args.eval))
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows consoles can't print every character: replace instead of crashing. Flush every
    # line, so progress is visible even when output is piped and the process later hangs.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace", line_buffering=True)

    parser = argparse.ArgumentParser(
        prog="taxi-agent",
        description="Answer questions about NYC yellow-taxi trips (January 2024) with DuckDB SQL.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_setup = sub.add_parser("setup", help="download the data, build data/taxi.duckdb, check .env")
    p_setup.add_argument("--force", action="store_true", help="re-download and rebuild")
    p_setup.set_defaults(func=cmd_setup)

    p_ask = sub.add_parser("ask", help="answer one question; prints the answer, the SQL and the rows")
    p_ask.add_argument("question")
    p_ask.add_argument("--model", default=config.MODEL, choices=sorted(config.PRICES))
    p_ask.set_defaults(func=cmd_ask)

    p_show = sub.add_parser("show", help="one run's trace, step by step (like EXPLAIN ANALYZE)")
    p_show.add_argument("run", help="a run id, a path to a .jsonl trace, or 'last'")
    p_show.set_defaults(func=cmd_show)

    p_eval = sub.add_parser("eval", help="run evals/cases.toml through the agent and check every answer")
    p_eval.add_argument("--repeat", type=int, default=1, help="run the whole suite N times")
    p_eval.add_argument("--concurrency", type=int, default=config.EVAL_CONCURRENCY,
                        help=f"runs in flight at once (default {config.EVAL_CONCURRENCY})")
    p_eval.add_argument("--only", help="comma-separated case ids, e.g. typ01,edg03")
    p_eval.set_defaults(func=cmd_eval)

    p_cases = sub.add_parser("cases", help="print every eval case with what its reference SQL returns")
    p_cases.set_defaults(func=cmd_cases)

    p_analyze = sub.add_parser("analyze", help="totals across one eval's traces")
    p_analyze.add_argument("--eval", help="eval id, e.g. eval-20261203T170000Z (default: the latest)")
    p_analyze.set_defaults(func=cmd_analyze)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
