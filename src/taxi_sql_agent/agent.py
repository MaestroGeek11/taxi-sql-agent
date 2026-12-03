"""The agent loop (DESIGN.md): redact the question, plan, act with run_sql until submit_answer,
and re-run the submitted SQL on the host to get the rows that are returned.

One Agent can serve several runs at once (the eval does): the Anthropic client is thread-safe,
and each run has its own DuckDB cursor, its own conversation and its own trace file.
"""

from __future__ import annotations

import json
import platform
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
import duckdb

from . import __version__, config, llm, prompts
from .redact import redact
from .sandbox import Sandbox, SqlRejected, SqlTimeout, open_database
from .trace import Trace, new_run_id

SQL_ERRORS = (SqlRejected, SqlTimeout, duckdb.Error)


class AgentError(Exception):
    """The run can't produce a complete answer; the message says why."""


@dataclass
class RunResult:
    run_id: str
    trace_path: Path
    question: str  # after redaction
    outcome: str = "error"  # answered | cannot_answer | error
    sql: str = ""
    answer: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    error: str | None = None
    wall_ms: float = 0.0
    sql_calls: int = 0  # run_sql calls the model made
    sql_ms: float = 0.0
    totals: llm.Totals = field(default_factory=llm.Totals)


def _ms_since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def git_info() -> dict:
    """The commit the code came from, and whether the working tree had changes on top."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], cwd=config.ROOT, capture_output=True, text=True,
                              timeout=10, check=True)
        return done.stdout.strip()

    try:
        return {"sha": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.SubprocessError):
        return {"sha": None, "dirty": None}


def data_info() -> dict:
    """Short SHA-256 of each data file, from the manifest `setup` wrote."""
    try:
        manifest = json.loads(config.MANIFEST_PATH.read_text(encoding="utf-8"))
        return {name: info["sha256"][:12] for name, info in manifest["files"].items()}
    except (OSError, ValueError, KeyError):
        return {}


class Agent:
    def __init__(self, model: str = config.MODEL, db_path: Path = config.DB_PATH,
                 traces_dir: Path = config.TRACES_DIR):
        if model not in config.PRICES:
            raise ValueError(f"no list price for {model!r} in config.PRICES")
        self.model = model
        self.traces_dir = traces_dir
        self._api_key = llm.load_api_key()
        self.client = llm.make_client(self._api_key)
        self.con = open_database(db_path)
        self._cursor_lock = threading.Lock()
        self.system_prompt = prompts.build_system_prompt(prompts.read_schema(self.con))
        self.prompt_version = prompts.prompt_version(self.system_prompt)
        self.meta = {
            "git": git_info(),
            "data_sha256": data_info(),
            "versions": {
                "taxi_sql_agent": __version__,
                "python": platform.python_version(),
                "anthropic": anthropic.__version__,
                "duckdb": duckdb.__version__,
            },
        }

    def close(self) -> None:
        self.con.close()

    def _call(self, trace: Trace, totals: llm.Totals, step: str, messages: list, tools=None):
        return llm.call(self.client, trace, totals, step=step, model=self.model,
                        prompt_version=self.prompt_version, system=self.system_prompt,
                        messages=messages, tools=tools)

    def run(self, question: str, case_id: str | None = None, category: str | None = None) -> RunResult:
        run_id = new_run_id()
        secrets = (self._api_key,)
        trace = Trace(run_id, self.traces_dir, secrets=secrets)
        clean_question, redactions = redact(question, secrets)
        result = RunResult(run_id=run_id, trace_path=trace.path, question=clean_question)
        totals = result.totals
        sandbox = None
        where, last_sql = "start", None
        try:
            trace.event(
                "run_start",
                input=clean_question,
                redactions=redactions,
                case_id=case_id,
                category=category,
                model=self.model,
                settings={
                    **llm.SETTINGS,
                    "max_model_calls": config.MAX_MODEL_CALLS,
                    "sql_timeout_s": config.SQL_TIMEOUT_S,
                    "max_rows_to_model": config.MAX_ROWS_TO_MODEL,
                    "max_final_rows": config.MAX_FINAL_ROWS,
                },
                prompt_version=self.prompt_version,
                **trace.attach("system_prompt", self.system_prompt, field="system_prompt"),
                **self.meta,
            )
            # The connection is shared between runs; making a cursor is the one shared step.
            with self._cursor_lock:
                sandbox = Sandbox(self.con)

            # PLAN: one call, no tools.
            where = "plan"
            messages = [{"role": "user", "content": prompts.plan_request(clean_question)}]
            response = self._call(trace, totals, "plan", messages)
            plan = llm.text_of(response.content)
            if not plan:
                raise AgentError("the plan step returned no text")
            trace.event("plan", text=plan)
            # Pass the plan back as text only. Its thinking block is bound to the request that
            # made it, which had no tools; replaying it in a request with tools is a 400
            # ("The `tools` list differs from the one this block was created with").
            # Its summary is already in the trace.
            messages += [
                {"role": "assistant", "content": plan},
                {"role": "user", "content": prompts.ACT_REQUEST},
            ]

            # ACT: the model calls run_sql until submit_answer is accepted.
            final = None
            while final is None:
                where = "act"
                if totals.model_calls >= config.MAX_MODEL_CALLS:
                    raise AgentError(
                        f"no accepted submit_answer after {config.MAX_MODEL_CALLS} model calls (the limit)"
                    )
                response = self._call(trace, totals, "act", messages, tools=prompts.TOOLS)
                messages.append({"role": "assistant", "content": response.content})
                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if not tool_uses:
                    raise AgentError(
                        f"the model ended its turn (stop_reason={response.stop_reason}) "
                        "without calling submit_answer"
                    )
                results = []
                for block in tool_uses:
                    where, last_sql = block.name, block.input.get("sql")
                    if block.name == "run_sql":
                        text, is_error = self._run_sql(sandbox, trace, block, result)
                    elif block.name == "submit_answer":
                        final, text, is_error = self._submit(sandbox, trace, block)
                        if final is not None:
                            break
                    else:
                        text, is_error = f"unknown tool {block.name!r}: use run_sql or submit_answer", True
                        trace.event("tool_call", tool=block.name, tool_use_id=block.id,
                                    input=block.input, ok=False, duration_ms=0.0,
                                    error_type="UnknownTool", error=text)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": text, "is_error": is_error})
                if final is None:
                    messages.append({"role": "user", "content": results})

            where = "final"
            trace.event(
                "final",
                status=final["status"],
                sql=final["sql"],
                answer=final["answer"],
                columns=final["columns"],
                row_count=len(final["rows"]),
                **trace.payload("final_rows", final["rows"], field="rows"),
            )
            result.outcome, result.sql, result.answer = final["status"], final["sql"], final["answer"]
            result.columns, result.rows = final["columns"], final["rows"]
        except Exception as exc:
            result.outcome = "error"
            result.error = f"{type(exc).__name__}: {exc}"
            trace.event("error", where=where, error_type=type(exc).__name__, message=str(exc),
                        context={"model_calls": totals.model_calls, "sql_calls": result.sql_calls,
                                 "last_sql": last_sql})
        except BaseException as exc:  # Ctrl+C: record it, then let it stop the program
            result.outcome = "error"
            result.error = f"{type(exc).__name__}: interrupted"
            trace.event("error", where=where, error_type=type(exc).__name__, message="interrupted",
                        context={"model_calls": totals.model_calls, "sql_calls": result.sql_calls,
                                 "last_sql": last_sql})
            raise
        finally:
            if sandbox is not None:
                sandbox.close()
            result.wall_ms = trace.elapsed_ms()
            trace.event(
                "run_end",
                outcome=result.outcome,
                wall_ms=result.wall_ms,
                model_calls=totals.model_calls,
                sql_calls=result.sql_calls,
                retries=totals.retries,
                input_tokens=totals.input_tokens,
                output_tokens=totals.output_tokens,
                cache_read_tokens=totals.cache_read_tokens,
                cache_write_tokens=totals.cache_write_tokens,
                total_tokens=totals.tokens,
                cost_usd=round(totals.cost_usd, 6),
                model_ms=round(totals.model_ms, 1),
                sql_ms=round(result.sql_ms, 1),
                error=result.error,
            )
            trace.close()
        return result

    def _run_sql(self, sandbox: Sandbox, trace: Trace, block, result: RunResult) -> tuple[str, bool]:
        sql = block.input.get("sql", "")
        started = time.perf_counter()
        try:
            res = sandbox.run(sql)
        except SQL_ERRORS as exc:
            ms = _ms_since(started)
            result.sql_calls += 1
            result.sql_ms += ms
            trace.event("tool_call", tool="run_sql", tool_use_id=block.id, input={"sql": sql},
                        ok=False, duration_ms=ms, error_type=type(exc).__name__, error=str(exc))
            return f"{type(exc).__name__}: {exc}", True  # the model reads the error and fixes it
        ms = _ms_since(started)
        result.sql_calls += 1
        result.sql_ms += ms
        output = {"columns": res.columns, "rows": res.json_rows(), "truncated": res.truncated}
        text, redactions = redact(json.dumps(output, ensure_ascii=False), trace.secrets)
        trace.event(
            "tool_call",
            tool="run_sql",
            tool_use_id=block.id,
            input={"sql": sql},
            ok=True,
            duration_ms=ms,
            rows=len(res.rows),
            truncated=res.truncated,
            columns=res.columns,
            **({"redactions": redactions} if redactions else {}),
            **trace.payload("run_sql", output),
        )
        return text, False

    def _submit(self, sandbox: Sandbox, trace: Trace, block) -> tuple[dict | None, str, bool]:
        """Accept the answer, or return an error the model can fix. The host re-runs the SQL."""
        args = block.input
        status = args.get("status")
        sql = (args.get("sql") or "").strip()
        answer = (args.get("answer") or "").strip()
        started = time.perf_counter()
        res, error, error_type = None, None, None
        if status == "cannot_answer":
            pass  # nothing to run: the data can't answer, and the agent says so
        elif status != "answered":
            error, error_type = f"status must be 'answered' or 'cannot_answer', got {status!r}", "BadStatus"
        elif not sql:
            error, error_type = "status 'answered' needs the SQL query that produced the answer", "MissingSql"
        else:
            try:
                res = sandbox.run(sql, max_rows=config.MAX_FINAL_ROWS)
            except SQL_ERRORS as exc:
                error = f"the submitted SQL failed when re-run: {type(exc).__name__}: {exc}"
                error_type = type(exc).__name__
            else:
                if res.truncated:
                    error = (f"the submitted SQL returns more than {config.MAX_FINAL_ROWS} rows; "
                             "return only the rows that answer the question")
                    error_type = "TooManyRows"
        ms = _ms_since(started)
        if error:
            trace.event("tool_call", tool="submit_answer", tool_use_id=block.id, input=args,
                        ok=False, duration_ms=ms, error_type=error_type, error=error)
            return None, error, True
        rows = res.json_rows() if res else []
        trace.event("tool_call", tool="submit_answer", tool_use_id=block.id, input=args,
                    ok=True, duration_ms=ms, rows=len(rows))
        final = {"status": status, "sql": sql, "answer": answer,
                 "columns": res.columns if res else [], "rows": rows}
        return final, "accepted", False
