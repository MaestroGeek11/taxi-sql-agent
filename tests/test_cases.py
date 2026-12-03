"""The eval cases file: well formed, varied as the brief asks, and every reference a single SELECT."""

import duckdb

from taxi_sql_agent.evaluate import CATEGORIES, load_cases
from taxi_sql_agent.sandbox import check_statement


def test_cases_are_varied():
    cases = load_cases()
    assert len(cases) >= 25
    assert {c.category for c in cases} == set(CATEGORIES)
    assert sum(c.quirk_in_prompt == "no" for c in cases) >= 8  # messiness the prompt doesn't mention
    assert 2 <= sum(c.category == "ambiguous" for c in cases) <= 3
    assert all(len(c.references) >= 2 for c in cases if c.category == "ambiguous")


def test_every_reference_is_one_select():
    con = duckdb.connect()  # the parser needs no tables
    for case in load_cases():
        for ref in case.references:
            check_statement(con, ref["sql"])
