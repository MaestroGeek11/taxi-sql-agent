"""Command line: `taxi-agent setup` (more commands are added as the build goes on)."""

from __future__ import annotations

import argparse
import getpass
import sys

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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
