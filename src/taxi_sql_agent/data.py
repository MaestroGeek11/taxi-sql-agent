"""Download the January 2024 TLC files and load them, unchanged, into one DuckDB file.

Runs once, from `taxi-agent setup`. The agent itself never touches the network or the raw
files: it opens data/taxi.duckdb read-only with file access switched off (sandbox.py).
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from pathlib import Path

import duckdb

from . import config


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path) -> int:
    """Stream `url` into `dest` through a .part file; return the bytes written.

    Raises on an HTTP error or a short read, so a half-downloaded file is never used.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "taxi-sql-agent/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as out:
        expected = response.headers.get("Content-Length")
        written = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            written += len(chunk)
    if expected is not None and written != int(expected):
        part.unlink(missing_ok=True)
        raise RuntimeError(f"Incomplete download of {url}: {written} of {expected} bytes")
    part.replace(dest)
    return written


def _sql_path(path: Path) -> str:
    return str(path).replace("'", "''")


def build_database(trips_file: Path, zones_file: Path, db_path: Path) -> dict[str, int]:
    """Load both files as-is into a fresh DuckDB file, then swap it into place.

    No cleaning on purpose (DECISIONS.md D2): questions state their own filters.
    """
    building = db_path.with_name(db_path.name + ".building")
    building.unlink(missing_ok=True)
    con = duckdb.connect(str(building))
    try:
        con.execute(f"CREATE TABLE trips AS SELECT * FROM read_parquet('{_sql_path(trips_file)}')")
        con.execute(
            f"CREATE TABLE zones AS SELECT * FROM read_csv('{_sql_path(zones_file)}', header = true)"
        )
        rows = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("trips", "zones")}
    finally:
        con.close()
    db_path.unlink(missing_ok=True)
    building.replace(db_path)
    return rows


def table_rows(db_path: Path) -> dict[str, int]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("trips", "zones")}
    finally:
        con.close()


def setup(force: bool = False) -> dict:
    """Download (if missing), build the database (if missing) and write data/manifest.json."""
    started = time.perf_counter()
    files: dict[str, dict] = {}
    for name, spec in config.DATA_FILES.items():
        dest = config.RAW_DIR / spec["file"]
        if force or not dest.exists():
            print(f"downloading {spec['url']}")
            download(spec["url"], dest)
        files[name] = {
            "url": spec["url"],
            "path": dest.relative_to(config.ROOT).as_posix(),
            "bytes": dest.stat().st_size,
            "sha256": sha256_of(dest),
        }

    if force or not config.DB_PATH.exists():
        print("building data/taxi.duckdb")
        rows = build_database(
            config.RAW_DIR / config.DATA_FILES["trips"]["file"],
            config.RAW_DIR / config.DATA_FILES["zones"]["file"],
            config.DB_PATH,
        )
    else:
        rows = table_rows(config.DB_PATH)

    manifest = {
        "files": files,
        "tables": rows,
        "database": config.DB_PATH.relative_to(config.ROOT).as_posix(),
        "duckdb_version": duckdb.__version__,
    }
    config.MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["seconds"] = round(time.perf_counter() - started, 2)
    return manifest
