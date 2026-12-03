"""Does the agent's result match a reference result? Pure functions, no I/O (README rules).

- Column names are ignored. Every reference column must be matched by the values of some
  column of the agent's result; extra agent columns are fine.
- Numbers: a whole-number reference (a count) must match exactly. Any other number must agree
  to the precision the agent reported (18.17 matches 18.1734), but never looser than 1% of the
  reference, and always within a relative 1e-9 (float noise).
- Text: case and surrounding spaces are ignored. A date equals a timestamp at midnight of it.
- Row order counts only for ordered cases.
- Ranking (top-N) cases: see match_result.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass
class Verdict:
    passed: bool
    reason: str
    reference: int | None = None  # index of the reference that matched


def decimals(value) -> int:
    """Decimal places a number was reported with; trailing zeros don't count."""
    if isinstance(value, int):
        return 0
    d = value if isinstance(value, Decimal) else Decimal(repr(value))
    exponent = d.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return value
    if isinstance(value, str):
        try:
            return Decimal(value.strip().replace(",", ""))
        except InvalidOperation:
            return None
    return None


def _when(value):
    """Comparable key for dates and timestamps: a timestamp at midnight becomes its date."""
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.strip())
        except ValueError:
            return value.strip().casefold()
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0) and value.tzinfo is None:
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value).strip().casefold()


def values_equal(agent, ref) -> bool:
    if agent is None or ref is None:
        return agent is None and ref is None
    if isinstance(ref, bool) or isinstance(agent, bool):
        return agent == ref
    if isinstance(ref, (int, float, Decimal)):
        a = _number(agent)
        if a is None:
            return False
        if isinstance(ref, int):
            return Decimal(str(a)) == ref  # counts: exact
        r, x = float(ref), float(a)
        if not (math.isfinite(r) and math.isfinite(x)):
            return r == x or (math.isnan(r) and math.isnan(x))
        tolerance = max(min(0.5 * 10.0 ** -decimals(a), 0.01 * abs(r)), 1e-9 * abs(r))
        return abs(x - r) <= tolerance * (1 + 1e-9)
    if isinstance(ref, dt.timedelta):
        return isinstance(agent, dt.timedelta) and abs((agent - ref).total_seconds()) < 1e-6
    if isinstance(ref, (dt.date, dt.datetime)) or isinstance(agent, (dt.date, dt.datetime)):
        return _when(agent) == _when(ref)
    return str(agent).strip().casefold() == str(ref).strip().casefold()


def _match_rows(agent_rows, pool, combo, required, ordered) -> list[int] | None:
    """Pair every agent row with a distinct pool row; return the pool index for each agent row."""

    def same(arow, prow) -> bool:
        return all(values_equal(arow[i], prow[j]) for i, j in zip(combo, required))

    if ordered:
        return list(range(len(pool))) if all(same(a, p) for a, p in zip(agent_rows, pool)) else None
    used = [False] * len(pool)
    matched = []
    for arow in agent_rows:
        for k, prow in enumerate(pool):
            if not used[k] and same(arow, prow):
                used[k] = True
                matched.append(k)
                break
        else:
            return None
    return matched


def match_result(agent_cols, agent_rows, ref_cols, ref_rows, *, ordered=False, top_n=None,
                 rank_by=None) -> Verdict:
    """Compare one agent result with one reference result.

    Top-N: the reference lists every candidate with its rank value (`rank_by`). The agent must
    return the N best rows, where rows tied at the cutoff may fill the last places in any
    combination, or all be included; rows strictly above the cutoff must all be there, and
    the rows must come in non-increasing rank order. The rank column itself is optional.
    """
    agent_rows = [tuple(r) for r in agent_rows]
    ref_rows = [tuple(r) for r in ref_rows]
    rank, above = None, 0
    if top_n is None:
        if len(agent_rows) != len(ref_rows):
            return Verdict(False, f"{len(agent_rows)} rows, the reference has {len(ref_rows)}")
        pool, required = ref_rows, list(range(len(ref_cols)))
    else:
        rank = ref_cols.index(rank_by)
        ranked = sorted((r for r in ref_rows if r[rank] is not None), key=lambda r: r[rank], reverse=True)
        n = min(top_n, len(ranked))
        cutoff = ranked[n - 1][rank] if n else None
        pool = [r for r in ranked if n and r[rank] >= cutoff]
        above = sum(1 for r in pool if r[rank] > cutoff)
        if not n <= len(agent_rows) <= len(pool):
            span = f"{n}" if len(pool) == n else f"{n} to {len(pool)} (rows tied at the cutoff may be added)"
            return Verdict(False, f"{len(agent_rows)} rows, expected {span}")
        required = [j for j in range(len(ref_cols)) if j != rank]
    if not agent_rows and not pool:
        return Verdict(True, "both empty")

    candidates = []
    for j in required:
        cols = [i for i in range(len(agent_cols))
                if all(any(values_equal(a[i], p[j]) for p in pool) for a in agent_rows)]
        if not cols:
            example = pool[0][j] if pool else None
            return Verdict(False, f"no column of the result matches reference column {ref_cols[j]!r} "
                                  f"(reference values like {example!r})")
        candidates.append(cols)

    reason = "rows don't pair up with the reference rows"
    for combo in itertools.product(*candidates):
        if len(set(combo)) < len(combo):
            continue
        matched = _match_rows(agent_rows, pool, combo, required, ordered and top_n is None)
        if matched is None:
            if ordered and top_n is None and _match_rows(agent_rows, pool, combo, required, False):
                reason = "same rows, but not in the reference's order"
            continue
        if top_n is not None:
            if not set(range(above)) <= set(matched):
                reason = "a row ranked above the cutoff is missing"
                continue
            ranks = [pool[k][rank] for k in matched]
            if any(x < y for x, y in zip(ranks, ranks[1:])):
                reason = "rows are not in ranking order"
                continue
        return Verdict(True, "matches")
    return Verdict(False, reason)


def check_case(expect, outcome, cols, rows, references, *, ordered=False, top_n=None,
               rank_by=None) -> Verdict:
    """The verdict for one run. `references` is a list of (columns, rows), one per reading."""
    if expect == "cannot_answer":
        if outcome == "cannot_answer":
            return Verdict(True, "declined, as expected")
        return Verdict(False, f"expected a decline, got {outcome}")
    if outcome == "cannot_answer":
        return Verdict(False, "declined a question the data can answer")
    if outcome != "answered":
        return Verdict(False, f"no answer (run {outcome})")
    reasons = []
    for index, (ref_cols, ref_rows) in enumerate(references):
        verdict = match_result(cols, rows, ref_cols, ref_rows, ordered=ordered, top_n=top_n, rank_by=rank_by)
        if verdict.passed:
            return Verdict(True, f"matches reference {index + 1}", index)
        reasons.append(verdict.reason if len(references) == 1 else f"ref {index + 1}: {verdict.reason}")
    return Verdict(False, "; ".join(reasons))
