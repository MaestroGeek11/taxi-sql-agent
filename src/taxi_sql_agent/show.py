"""`taxi-agent show <run_id|last>`: one run, read like EXPLAIN ANALYZE.

Every step with when it happened, how long it took, its tokens and the rows or bytes it
retrieved; then time and tokens per step type, and what is left over (our own code and waits).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from . import config


def find_trace(ref: str, traces_dir: Path = config.TRACES_DIR) -> Path:
    if ref == "last":
        files = list(traces_dir.glob("*.jsonl"))
        if not files:
            raise FileNotFoundError(f"no traces in {traces_dir}")
        return max(files, key=lambda p: p.stat().st_mtime)
    for candidate in (Path(ref), traces_dir / f"{ref}.jsonl"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"no trace {ref!r} in {traces_dir}")


def _sec(ms: float) -> str:
    return f"{ms / 1000:.2f} s"


def _block(text: str, indent: int = 14, width: int = 110) -> list[str]:
    pad = " " * indent
    lines = []
    for raw in str(text).strip().splitlines() or [""]:
        lines += textwrap.wrap(raw, width=width, initial_indent=pad, subsequent_indent=pad + "  ") or [pad]
    return lines


def _row(seq, t_ms, step, took="", tokens="", what="") -> str:
    return f"{seq:>3}  {t_ms / 1000:6.2f}s  {step:<22} {took:>8}  {tokens:>15}  {what}".rstrip()


def _bytes(event: dict, field: str) -> str:
    size = event.get(f"{field}_bytes")
    return "" if size is None else f"{size:,} B" + (" (cut, full copy saved)" if event.get(f"{field}_cut") else "")


def render(events: list[dict]) -> str:
    start = next((e for e in events if e["type"] == "run_start"), {})
    end = next((e for e in events if e["type"] == "run_end"), None)
    out = []

    head = f"run {events[0]['run_id']}"
    if end:
        head += (f"   {end['outcome'].upper()}   {_sec(end['wall_ms'])}   {end['model_calls']} model calls"
                 f"   {end['sql_calls']} SQL calls   {end['total_tokens']:,} tokens   ${end['cost_usd']:.4f}")
    else:
        head += "   (no run_end line: still running, or the process was killed)"
    out.append(head)
    git = start.get("git") or {}
    data = ", ".join(f"{k} {v}" for k, v in (start.get("data_sha256") or {}).items())
    out.append(f"model {start.get('model')}   prompt {start.get('prompt_version')}   "
               f"git {(git.get('sha') or '?')[:7]}{' +uncommitted changes' if git.get('dirty') else ''}   data {data}")
    if start.get("case_id"):
        out.append(f"eval case {start['case_id']} ({start.get('category')})")
    out.append(f"question: {start.get('input')}")
    if start.get("redactions"):
        out.append(f"redacted before use: {start['redactions']}")
    out.append("")
    out.append(f"{'#':>3}  {'at':>7}  {'step':<22} {'time':>8}  {'tokens in/out':>15}  retrieved / result")

    groups: dict[str, list[float]] = {}  # step type -> [count, ms, tokens in, tokens out]

    def add(group: str, ms: float, tin: int = 0, tout: int = 0) -> None:
        g = groups.setdefault(group, [0, 0.0, 0, 0])
        g[0] += 1
        g[1] += ms
        g[2] += tin
        g[3] += tout

    for e in events:
        t, seq, at = e["type"], e["seq"], e["t_ms"]
        if t == "model_call":
            tin = e["input_tokens"] + e.get("cache_read_tokens", 0) + e.get("cache_write_tokens", 0)
            called = ", ".join(e.get("tools_called") or []) or "text"
            cache = ""
            if e.get("cache_read_tokens") or e.get("cache_write_tokens"):
                cache = (f"  [in: {e.get('cache_read_tokens', 0):,} read from cache, "
                         f"{e.get('cache_write_tokens', 0):,} written to it]")
            out.append(_row(seq, at, f"model {e['step']} #{e['call_index']}", _sec(e["latency_ms"]),
                            f"{tin:,} / {e['output_tokens']:,}", f"-> {called}  ({e['stop_reason']}){cache}"))
            add(f"model: {e['step']}", e["latency_ms"], tin, e["output_tokens"])
        elif t == "plan":
            out.append(_row(seq, at, "plan"))
            out += _block(e["text"])
        elif t == "tool_call":
            if e.get("ok"):
                if e["tool"] == "run_sql":
                    what = f"{e['rows']} rows{' (more not shown)' if e.get('truncated') else ''}, {_bytes(e, 'output')}"
                else:
                    what = f"accepted, {e.get('rows', 0)} rows"
            else:
                what = f"ERROR {e.get('error_type')}: {e.get('error')}"
            out.append(_row(seq, at, e["tool"], _sec(e["duration_ms"]), "", what))
            sql = (e.get("input") or {}).get("sql")
            if sql:
                out += _block(sql)
            add(e["tool"], e["duration_ms"])
        elif t == "retry":
            out.append(_row(seq, at, f"retry ({e['status']})", "", "",
                            f"attempt {e['attempt']}, waiting {e['wait_s']} s"))
        elif t == "error":
            out.append(_row(seq, at, "ERROR", "", "", f"{e['error_type']} in {e['where']}: {e['message']}"))
        elif t == "final":
            out.append(_row(seq, at, f"final: {e['status']}", "", "",
                            f"{e['row_count']} rows, {_bytes(e, 'rows')}"))
            out += _block(f"answer: {e['answer']}")
        elif t in ("run_start", "run_end"):
            out.append(_row(seq, at, t))

    if end:
        out.append("")
        out.append(f"{'by step type':<22} {'calls':>5}  {'time':>9}  {'share':>5}  tokens in / out")
        wall = end["wall_ms"] or 1.0
        accounted = 0.0
        for group, (n, ms, tin, tout) in groups.items():
            accounted += ms
            tokens = f"{tin:,} / {tout:,}" if group.startswith("model") else ""
            out.append(f"{group:<22} {n:>5}  {_sec(ms):>9}  {ms / wall:>5.0%}  {tokens}")
        rest = max(wall - accounted, 0.0)
        out.append(f"{'our code + waits':<22} {'':>5}  {_sec(rest):>9}  {rest / wall:>5.0%}")
        out.append(f"{'total':<22} {'':>5}  {_sec(wall):>9}  {'100%':>5}  "
                   f"{end['input_tokens'] + end['cache_read_tokens'] + end['cache_write_tokens']:,} / "
                   f"{end['output_tokens']:,}   ${end['cost_usd']:.4f}")
        if end.get("error"):
            out.append(f"run failed: {end['error']}")
    return "\n".join(out)
