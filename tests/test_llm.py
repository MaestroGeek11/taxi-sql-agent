"""Cost at list price, including prompt-cache writes and reads (config.PRICES)."""

from types import SimpleNamespace

import pytest

from taxi_sql_agent import config
from taxi_sql_agent.llm import Totals, cost_usd


def usage(inp=0, out=0, write=0, read=0):
    return SimpleNamespace(input_tokens=inp, output_tokens=out,
                           cache_creation_input_tokens=write, cache_read_input_tokens=read)


def test_haiku_prices_match_the_cache_multipliers():
    p = config.PRICES["claude-haiku-5-5"]
    assert p["cache_write"] == pytest.approx(1.25 * p["input"])  # 5-minute cache write
    assert p["cache_read"] == pytest.approx(0.1 * p["input"])


def test_cost_prices_each_kind_of_token():
    # 1M uncached input $0.10, 1M output $0.50, 1M cache write $0.125, 1M cache read $0.01
    one_m = 1_000_000
    assert cost_usd("claude-haiku-5-5", usage(inp=one_m)) == pytest.approx(0.10)
    assert cost_usd("claude-haiku-5-5", usage(out=one_m)) == pytest.approx(0.50)
    assert cost_usd("claude-haiku-5-5", usage(write=one_m)) == pytest.approx(0.125)
    assert cost_usd("claude-haiku-5-5", usage(read=one_m)) == pytest.approx(0.01)


def test_cost_handles_missing_cache_fields():
    u = usage(inp=2000, out=100)
    u.cache_creation_input_tokens = None  # the API may send null when nothing was cached
    u.cache_read_input_tokens = None
    assert cost_usd("claude-haiku-5-5", u) == pytest.approx((2000 * 0.10 + 100 * 0.50) / 1_000_000)


def test_total_tokens_count_cached_input_too():
    t = Totals(input_tokens=500, output_tokens=200, cache_read_tokens=2970, cache_write_tokens=0)
    assert t.tokens == 500 + 200 + 2970
