"""`taxi-agent analyze`: totals across one eval's runs and their traces. It counts; it doesn't judge.

- failure rate by category, and by whether the case's quirk is stated in the prompt
- time and tokens by step type: the plan call, the act calls, run_sql, submit_answer, the rest
- calls per run
- repeated identical tool calls (within a run, and the most frequent SQL across runs)
- error types: failed tool calls by kind, runs that ended in an error, 429 retries, timeouts
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from . import config
from .evaluate import CATEGORIES, QUIRK_TAGS, percentile
from .trace import read_trace


def _norm_sql(sql: str | None) -> str:
    return " ".join((sql or "").split()).rstrip(";").strip().casefold()


def load_records(eval_id: str | None) -> tuple[str, list[dict]]:
    if eval_id is None:
        files = sorted(config.RESULTS_DIR.glob("eval-*.jsonl"))
        if not files:
            raise FileNotFoundError(f"no eval results in {config.RESULTS_DIR}: run `taxi-agent eval` first")
        path = files[-1]
    else:
        path = config.RESULTS_DIR / f"{eval_id}.jsonl"
        if not path.exists():
            raise FileNotFoundError(f"no results file {path}")
    with path.open(encoding="utf-8") as f:
        return path.stem, [json.loads(line) for line in f if line.strip()]


def analyze(eval_id: str | None = None) -> str:
    eval_id, records = load_records(eval_id)
    traces = {r["run_id"]: read_trace(config.ROOT / r["trace"]) for r in records}
    first = records[0]
    out = [f"analyze {eval_id}: {len(records)} runs   git {first['git_sha'][:7]}   "
           f"model {first['model']}   prompt {first['prompt_version']}"]

    # 1. Failures
    def fail_line(label: str, group: list[dict]) -> str:
        failed = sum(not r["passed"] for r in group)
        return f"  {label:<12} {failed:>3} of {len(group):>3} failed   {100 * failed / len(group):5.1f}%"

    out += ["", "failure rate by category"]
    out += [fail_line(c, g) for c in CATEGORIES if (g := [r for r in records if r["category"] == c])]
    out.append(fail_line("all", records))
    out += ["failure rate by whether the case's quirk is in the prompt"]
    out += [fail_line(q, g) for q in QUIRK_TAGS if (g := [r for r in records if r["quirk_in_prompt"] == q])]
    by_case: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_case[r["case_id"]].append(r)
    failing = [f"{cid} {sum(not r['passed'] for r in rs)}/{len(rs)}"
               for cid, rs in sorted(by_case.items()) if any(not r["passed"] for r in rs)]
    out.append("cases with a failure (failed/runs): " + (", ".join(failing) or "none"))

    # 2. Time and tokens by step type
    steps: dict[str, dict] = defaultdict(lambda: {"calls": 0, "ms": 0.0, "in": 0, "out": 0, "cost": 0.0,
                                                  "cache_read": 0, "cache_write": 0})
    wall = 0.0
    for events in traces.values():
        for e in events:
            if e["type"] == "model_call":
                s = steps[f"model: {e['step']}"]
                s["calls"] += 1
                s["ms"] += e["latency_ms"]
                s["in"] += e["input_tokens"] + e.get("cache_read_tokens", 0) + e.get("cache_write_tokens", 0)
                s["cache_read"] += e.get("cache_read_tokens", 0)
                s["cache_write"] += e.get("cache_write_tokens", 0)
                s["out"] += e["output_tokens"]
                s["cost"] += e["cost_usd"]
            elif e["type"] == "tool_call":
                s = steps[e["tool"]]
                s["calls"] += 1
                s["ms"] += e["duration_ms"]
            elif e["type"] == "run_end":
                wall += e["wall_ms"]
    tin = sum(s["in"] for s in steps.values()) or 1
    tout = sum(s["out"] for s in steps.values()) or 1
    cost = sum(s["cost"] for s in steps.values())
    out += ["", f"time and tokens by step type (summed over the {len(traces)} runs)",
            f"  {'step':<16} {'calls':>5} {'time s':>8} {'share':>6} {'ms/call':>8} "
            f"{'tokens in':>10} {'share':>6} {'tokens out':>10} {'share':>6} {'cost $':>8}"]
    for name, s in sorted(steps.items(), key=lambda kv: -kv[1]["ms"]):
        out.append(f"  {name:<16} {s['calls']:>5} {s['ms'] / 1000:>8.1f} {s['ms'] / wall:>6.1%} "
                   f"{s['ms'] / s['calls']:>8.0f} {s['in']:>10,} {s['in'] / tin:>6.1%} "
                   f"{s['out']:>10,} {s['out'] / tout:>6.1%} {s['cost']:>8.4f}")
    rest = wall - sum(s["ms"] for s in steps.values())
    out.append(f"  {'our code + waits':<16} {'':>5} {rest / 1000:>8.1f} {rest / wall:>6.1%}")
    out.append(f"  {'total':<16} {'':>5} {wall / 1000:>8.1f} {'100%':>6} {'':>8} {tin:>10,} {'':>6} "
               f"{tout:>10,} {'':>6} {cost:>8.4f}")
    # Input tokens by how they were billed: uncached (1x), written to the cache (1.25x), read from it (0.1x).
    for name, s in sorted(steps.items()):
        if name.startswith("model") and s["in"]:
            uncached = s["in"] - s["cache_read"] - s["cache_write"]
            out.append(f"  {name + ' input':<22} uncached {uncached:>9,} ({uncached / s['in']:.0%})   "
                       f"cache write {s['cache_write']:>9,} ({s['cache_write'] / s['in']:.0%})   "
                       f"cache read {s['cache_read']:>9,} ({s['cache_read'] / s['in']:.0%})")

    # 3. Calls per run
    mc = [r["model_calls"] for r in records]
    sc = [r["sql_calls"] for r in records]
    out += ["", f"per run: model calls p50 {percentile(mc, 50)} p95 {percentile(mc, 95)} max {max(mc)}   "
                f"run_sql calls p50 {percentile(sc, 50)} p95 {percentile(sc, 95)} max {max(sc)}"]

    # 4. Repeated identical tool calls
    extra_total, runs_with_repeats, answered, final_seen = 0, 0, 0, 0
    within: Counter = Counter()
    across: Counter = Counter()
    across_cases: dict[str, set] = defaultdict(set)
    for r in records:
        events = traces[r["run_id"]]
        sqls = [_norm_sql(e["input"].get("sql")) for e in events
                if e["type"] == "tool_call" and e["tool"] == "run_sql"]
        counts = Counter(sqls)
        extra = sum(n - 1 for n in counts.values() if n > 1)
        if extra:
            runs_with_repeats += 1
            extra_total += extra
        for sql, n in counts.items():
            across[sql] += n
            across_cases[sql].add(r["case_id"])
            if n > 1:
                within[(r["case_id"], sql)] += n - 1
        final = next((e for e in events if e["type"] == "final" and e["status"] == "answered"), None)
        if final:
            answered += 1
            final_seen += _norm_sql(final["sql"]) in counts
    out += ["", "repeated identical tool calls",
            f"  same SQL sent to run_sql twice or more in one run: {extra_total} extra calls, "
            f"in {runs_with_repeats} of {len(records)} runs"]
    for (cid, sql), n in within.most_common(3):
        out.append(f"    {cid}: {n} extra: {sql[:100]}")
    out.append(f"  submitted SQL the model had already run with run_sql: {final_seen} of {answered} "
               "answered runs (the host then runs it again)")
    out.append("  most frequent run_sql texts across runs:")
    for sql, n in across.most_common(3):
        out.append(f"    x{n} in {len(across_cases[sql])} cases: {sql[:100]}")

    # 5. Error types
    tool_errors: Counter = Counter()
    run_errors: Counter = Counter()
    retries = 0
    for events in traces.values():
        for e in events:
            if e["type"] == "tool_call" and not e.get("ok"):
                tool_errors[(e["tool"], e.get("error_type"))] += 1
            elif e["type"] == "error":
                run_errors[e["error_type"]] += 1
            elif e["type"] == "retry":
                retries += 1
    timeouts = sum(n for (_, kind), n in tool_errors.items() if kind == "SqlTimeout")
    out += ["", "error types",
            "  failed tool calls: " + (", ".join(f"{tool} {kind} x{n}" for (tool, kind), n
                                                  in tool_errors.most_common()) or "none"),
            "  runs that ended in an error: " + (", ".join(f"{k} x{n}" for k, n in run_errors.most_common())
                                                  or "none"),
            f"  SQL timeouts (10 s limit): {timeouts}   429 retries: {retries}",
            "  outcomes: " + ", ".join(f"{k} {n}" for k, n in Counter(r["outcome"] for r in records).most_common())]
    return "\n".join(out)
