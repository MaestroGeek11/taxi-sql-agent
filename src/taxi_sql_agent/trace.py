"""One JSONL trace per run: every event is redacted, appended and flushed as it happens (D8).

Long outputs are cut in the trace line, with their size and SHA-256, and the full (redacted)
copy is saved beside the trace in traces/<run_id>/, named after the event it belongs to.
"""

from __future__ import annotations

import hashlib
import json
import secrets as pyrandom
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .redact import redact, redact_obj


def new_run_id() -> str:
    """Sortable by time: 20261203T154512Z-3fa2."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + pyrandom.token_hex(2)


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


class Trace:
    def __init__(self, run_id: str, directory: Path = config.TRACES_DIR, secrets: tuple[str, ...] = ()):
        directory.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.directory = directory
        self.path = directory / f"{run_id}.jsonl"
        self.secrets = secrets
        self.seq = 0
        self._t0 = time.perf_counter()
        self._file = self.path.open("a", encoding="utf-8")

    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 1)

    def event(self, type_: str, **fields) -> dict:
        self.seq += 1
        record = {
            "run_id": self.run_id,
            "seq": self.seq,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "t_ms": self.elapsed_ms(),
            "type": type_,
            **fields,
        }
        record = redact_obj(record, self.secrets)
        self._file.write(_dumps(record) + "\n")
        self._file.flush()
        return record

    def _save(self, name: str, data: bytes, suffix: str) -> str:
        """Write bytes beside the trace, named after the next event; return the relative path.

        write_bytes, not write_text: on Windows write_text turns \\n into \\r\\n, and the file
        would no longer match the SHA-256 recorded in the trace.
        """
        full_dir = self.directory / self.run_id
        full_dir.mkdir(exist_ok=True)
        path = full_dir / f"{self.seq + 1:03d}-{name}{suffix}"
        path.write_bytes(data)
        return path.relative_to(self.directory).as_posix()

    def attach(self, name: str, text: str, field: str) -> dict:
        """Always save `text` beside the trace; the trace line gets its path, size and hash."""
        data = redact(text, self.secrets)[0].encode("utf-8")
        return {
            f"{field}_file": self._save(name, data, ".txt"),
            f"{field}_bytes": len(data),
            f"{field}_sha256": hashlib.sha256(data).hexdigest(),
        }

    def payload(self, name: str, value, field: str = "output") -> dict:
        """Fields describing `value` for a trace line: inline if short, else cut + saved in full."""
        text = redact(_dumps(value), self.secrets)[0]
        data = text.encode("utf-8")
        info = {f"{field}_bytes": len(data), f"{field}_sha256": hashlib.sha256(data).hexdigest()}
        if len(text) <= config.INLINE_OUTPUT_MAX_CHARS:
            return {field: json.loads(text), **info}
        return {
            f"{field}_preview": text[: config.INLINE_OUTPUT_MAX_CHARS],
            f"{field}_cut": True,
            f"{field}_file": self._save(name, data, ".json"),
            **info,
        }

    def close(self) -> None:
        self._file.close()


def read_trace(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
