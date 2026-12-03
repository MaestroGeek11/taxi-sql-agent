"""The eval matcher: the rules in README "How a run is checked"."""

import datetime as dt
from decimal import Decimal

import pytest

from taxi_sql_agent.matcher import check_case, decimals, match_result, values_equal


@pytest.mark.parametrize(
    "value, places",
    [(7, 0), (18.17, 2), (18.0, 0), (1200.0, 0), (1e-05, 5), (Decimal("18.170"), 2)],
)
def test_decimals_reported(value, places):
    assert decimals(value) == places


@pytest.mark.parametrize(
    "agent, ref",
    [
        (2964606, 2964606),
        (2964606.0, 2964606),  # a count that came back as a float
        (Decimal("2964606"), 2964606),
        ("2,964,606", 2964606),  # a number sent as text
        (18.17, 18.1734),  # rounded to 2 places: within 0.005
        (Decimal("18.17"), 18.1734),
        (18.0, 18.17),  # rounded to a whole number: within 0.5, and within 1% of 18.17
        (18.173412345678, 18.1734123456781),  # float noise
        (0.38, 0.38237),  # a percentage rounded to 2 places
        ("Manhattan", " manhattan "),
        (None, None),
        (dt.date(2024, 1, 15), dt.datetime(2024, 1, 15)),  # a date is that day's midnight
        ("2024-01-15", dt.date(2024, 1, 15)),
        (dt.datetime(2024, 1, 15, 8, 30), dt.datetime(2024, 1, 15, 8, 30)),
    ],
)
def test_values_that_match(agent, ref):
    assert values_equal(agent, ref)


@pytest.mark.parametrize(
    "agent, ref",
    [
        (2964605, 2964606),  # counts must match exactly
        (2964606.5, 2964606),
        (18.18, 18.1734),  # 0.0066 off at 2 places
        (17.0, 18.17),  # more than 0.5 off
        (0, 0.38237),  # rounding to 0 places can't hide a wrong answer: the 1% cap applies
        (0.4, 0.38237),  # 1 place: within 0.05 but 4.6% off, over the 1% cap
        (0.0038, 0.38),  # a fraction where a percentage was asked
        (None, 0),
        (0, None),
        ("Queens", "Manhattan"),
        (dt.datetime(2024, 1, 15, 8, 30), dt.date(2024, 1, 15)),
    ],
)
def test_values_that_differ(agent, ref):
    assert not values_equal(agent, ref)


REF = (["PULocationID", "trips"], [(1, 10), (2, 20)])


def test_column_names_order_and_extra_columns_are_ignored():
    agent = (["n", "name", "zone_id"], [(20, "b", 2), (10, "a", 1)])  # renamed, reordered, extra col, rows swapped
    assert match_result(*agent, *REF).passed


def test_every_reference_column_must_be_present():
    verdict = match_result(["trips"], [(10,), (20,)], *REF)
    assert not verdict.passed and "PULocationID" in verdict.reason


def test_row_count_must_match():
    verdict = match_result(["id", "n"], [(1, 10)], *REF)
    assert not verdict.passed and "1 rows" in verdict.reason


def test_values_must_pair_up_row_by_row():
    # Each column alone matches, but the rows mix them up.
    assert not match_result(["id", "n"], [(1, 20), (2, 10)], *REF).passed


def test_order_counts_only_when_ordered():
    agent = (["id", "n"], [(2, 20), (1, 10)])
    assert match_result(*agent, *REF).passed
    verdict = match_result(*agent, *REF, ordered=True)
    assert not verdict.passed and "order" in verdict.reason


ZONES = (["PULocationID", "trips"], [(1, 10), (162, 60), (132, 100), (230, 60), (237, 80), (161, 90), (236, 70)])


def top5(ids, with_counts=True):
    counts = dict(ZONES[1])
    if with_counts:
        return ["zone", "n"], [(i, counts[i]) for i in ids]
    return ["zone"], [(i,) for i in ids]


@pytest.mark.parametrize(
    "ids",
    [
        [132, 161, 237, 236, 162],  # 162 and 230 tie at the cutoff: either one may be fifth
        [132, 161, 237, 236, 230],
        [132, 161, 237, 236, 162, 230],  # or both
        [132, 161, 237, 236, 230, 162],  # in any order among themselves
    ],
)
def test_top_n_allows_ties_at_the_cutoff(ids):
    assert match_result(*top5(ids), *ZONES, top_n=5, rank_by="trips").passed


def test_top_n_rank_column_is_optional():
    assert match_result(*top5([132, 161, 237, 236, 162], with_counts=False), *ZONES, top_n=5, rank_by="trips").passed


def test_top_n_rows_above_the_cutoff_must_all_be_there():
    verdict = match_result(*top5([132, 161, 237, 162, 230]), *ZONES, top_n=5, rank_by="trips")
    assert not verdict.passed and "above the cutoff" in verdict.reason


def test_top_n_must_be_in_ranking_order():
    verdict = match_result(*top5([161, 132, 237, 236, 162]), *ZONES, top_n=5, rank_by="trips")
    assert not verdict.passed and "order" in verdict.reason


@pytest.mark.parametrize("ids", [[132, 161, 237, 236], [132, 161, 237, 236, 162, 230, 1]])
def test_top_n_row_count(ids):
    assert not match_result(*top5(ids), *ZONES, top_n=5, rank_by="trips").passed


def test_top_n_rejects_a_row_below_the_cutoff():
    assert not match_result(*top5([132, 161, 237, 236, 1]), *ZONES, top_n=5, rank_by="trips").passed


def test_decline_cases():
    assert check_case("cannot_answer", "cannot_answer", [], [], []).passed
    assert not check_case("cannot_answer", "answered", ["n"], [(1,)], []).passed
    assert not check_case("answer", "cannot_answer", [], [], [REF]).passed
    assert not check_case("answer", "error", [], [], [REF]).passed


def test_any_reference_may_match_and_the_match_is_named():
    by_id = (["id", "n"], [(56, 5), (57, 7)])
    combined = (["n"], [(12,)])
    verdict = check_case("answer", "answered", ["total"], [(12,)], [by_id, combined])
    assert verdict.passed and verdict.reference == 1
