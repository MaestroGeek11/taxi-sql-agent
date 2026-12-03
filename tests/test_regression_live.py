"""Regression test for the stage 5 bug (DEBUG_JOURNAL.md, problem 1).

At v1-phase1 the agent answered "Which borough had the most pickups in January 2024?" (case
typ06) with the right sentence, but submitted the whole borough breakdown (8 rows) instead of the
answer row, in 8 of 8 runs (e.g. trace 20261203T163552Z-16c2). This test runs the real agent on
that question RUNS times and checks every run with the eval's own matcher against the
hand-written reference. All runs must pass.

It calls the Anthropic API (about $0.002 a run), so it is skipped unless TAXI_LIVE=1:
    bash:        TAXI_LIVE=1 uv run pytest tests/test_regression_live.py -s
    PowerShell:  $env:TAXI_LIVE = '1'; uv run pytest tests/test_regression_live.py -s
"""

import os

import pytest

from taxi_sql_agent.evaluate import Checker, compute_references, load_cases
from taxi_sql_agent.sandbox import open_database

CASE_ID = "typ06"
RUNS = 3

pytestmark = pytest.mark.skipif(
    os.environ.get("TAXI_LIVE") != "1", reason="calls the Anthropic API; set TAXI_LIVE=1 to run"
)


def test_typ06_submits_the_answer_row_not_the_breakdown():
    from taxi_sql_agent.agent import Agent  # needs the API key in .env

    case = next(c for c in load_cases() if c.id == CASE_ID)
    con = open_database()  # the checker's own read-only connection, as in `eval`
    agent = Agent()
    try:
        checker = Checker(con, compute_references(con, [case]))
        lines, passed = [], 0
        for n in range(1, RUNS + 1):
            result = agent.run(case.question, case.id, case.category)
            verdict = checker.check(case, result)
            passed += verdict.passed
            lines.append(f"run {n}/{RUNS}  {result.run_id}  {result.outcome}  "
                         f"{'PASS' if verdict.passed else 'FAIL'}: {verdict.reason}")
    finally:
        agent.close()
        con.close()
    report = "\n".join(lines)
    print(f"\n{CASE_ID}: {passed}/{RUNS} passed\n{report}")
    assert passed == RUNS, f"{CASE_ID}: {passed}/{RUNS} runs passed\n{report}"
