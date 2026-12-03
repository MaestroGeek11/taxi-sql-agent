"""The trace writer: numbered, flushed, redacted lines; long outputs cut, hashed and kept whole."""

import json

from taxi_sql_agent import config
from taxi_sql_agent.trace import Trace, read_trace


def test_events_are_numbered_flushed_and_redacted(tmp_path):
    trace = Trace("run-1", tmp_path, secrets=("topsecretvalue",))
    trace.event("run_start", input="hi from a@b.com", note="topsecretvalue")
    trace.event("plan", text="1. count rows")
    # Read while the file is still open: proves each line was flushed as it was written.
    lines = read_trace(tmp_path / "run-1.jsonl")
    trace.close()
    assert [line["seq"] for line in lines] == [1, 2]
    assert [line["type"] for line in lines] == ["run_start", "plan"]
    dumped = json.dumps(lines)
    assert "a@b.com" not in dumped and "topsecretvalue" not in dumped


def test_long_output_is_cut_hashed_and_saved_in_full(tmp_path):
    trace = Trace("run-2", tmp_path)
    big = [["x" * 100, i] for i in range(100)]
    info = trace.payload("run_sql", big)
    assert info["output_cut"] is True
    assert info["output_bytes"] > config.INLINE_OUTPUT_MAX_CHARS
    assert len(info["output_preview"]) == config.INLINE_OUTPUT_MAX_CHARS
    assert json.loads((tmp_path / info["output_file"]).read_text(encoding="utf-8")) == big
    small = trace.payload("run_sql", [[1, 2]])
    assert small["output"] == [[1, 2]] and "output_file" not in small
    trace.close()
