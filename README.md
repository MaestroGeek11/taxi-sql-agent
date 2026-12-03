# taxi-sql-agent

An agent that answers questions about NYC taxi trips by writing SQL, built for the e6data
AI Engineer Intern take-home: "build an agent, then improve it from its logs".

## Outcome

> Given a plain-English question about NYC yellow-taxi trips in January 2024, the agent returns
> the answer and the single DuckDB SQL query that produced it; a run passes when that query,
> re-run on its own, gives the same result as a hand-written reference query — or, if the data
> cannot answer the question, when the agent says so instead of guessing.

### What the agent returns

- `status`: `answered` or `cannot_answer`
- `sql`: the one query the answer comes from
- `rows`: what that query returns (the host re-runs it, so the rows always match the SQL)
- `answer`: one English sentence

### How a run is checked (no LLM judge)

1. The eval re-runs the agent's final SQL on its own read-only DuckDB connection, and runs the
   case's hand-written reference SQL (`evals/cases.toml`) straight in DuckDB.
2. "Same result" means (`src/taxi_sql_agent/matcher.py`, tested in `tests/test_matcher.py`):
   - the same number of rows;
   - every reference column is matched by the values of some column of the agent's result;
     column names are ignored and extra columns are fine;
   - whole numbers (counts) must match exactly. Other numbers must agree to the precision the
     agent reported (18.17 matches a reference of 18.1734), but never looser than 1% of the
     reference (so rounding 0.38 down to 0 fails); float noise below a relative 1e-9 is ignored;
   - text is compared ignoring case and surrounding spaces; a date equals a timestamp at
     midnight of that day;
   - row order is ignored unless the case is marked `ordered`.
3. Ranking ("top N") questions: the reference lists every candidate with its count. The agent
   must return the N best in ranking order. If rows tie at the N-th place, any of them may
   fill the last places, or all of them may be included. Including the count is optional.
4. Ambiguity: a case may list several reference queries, each labelled with the reading it
   encodes (for example "unknown rate code = 99" and "= 99 or NULL"). Matching any one passes,
   and the eval records which reading matched. Presentation choices (a zone by ID or by name, a
   day as a date or as a day of the month) are handled the same way. Three cases are honestly
   ambiguous; the rest have one intended reading.
5. A case marked `cannot_answer` passes only if the agent declines; declining a question the
   data can answer fails.
6. The English sentence is logged but not graded; the result rows are.

The references follow the same conventions as the agent's prompt: a question that names a period
filters on pickup time, a question that names no period uses every row, and unusual rows are
kept unless the question excludes them.

## Run it (three commands)

Needs [uv](https://docs.astral.sh/uv/) (it fetches Python 3.12 if needed) and an Anthropic API
key. Tested on Windows 11.

```
git clone https://github.com/MaestroGeek11/taxi-sql-agent taxi-sql-agent && cd taxi-sql-agent
uv run taxi-agent setup
uv run taxi-agent ask "Which 5 pickup zones had the most trips in January 2024?"
```

`setup` downloads the two TLC files, builds `data/taxi.duckdb` and, in a terminal, asks for your
API key (hidden) and saves it to `.env`, which git ignores. Without a terminal, copy
`.env.example` to `.env` and add the key there.

`ask` prints the answer, the SQL, the rows, and the run's trace file. To read a run step by
step, with the time, tokens and rows of each step:

```
uv run taxi-agent show last
```

Unit tests: `uv run pytest`.

## Evaluate it

```
uv run taxi-agent cases              # every case and what its reference SQL returns
uv run taxi-agent eval --repeat 3    # the whole suite three times, at most 5 runs at once
uv run taxi-agent analyze            # totals across the latest eval's traces
```

29 cases in six categories: typical, edge, large, ambiguous, malformed and adversarial. Each
case is tagged with whether the data quirk it touches is stated in the agent's prompt; 9 of them
touch messiness the prompt never mentions (found by `scripts/profile_quirks.py`). `eval` refuses
to run while the working tree has uncommitted changes, so the git SHA in every trace is the code
that ran. Verdicts go to `evals/results/<eval_id>.jsonl`, one line per run with its trace path.

## Where things are

- `DESIGN.md`: architecture, tools, trace schema, repo layout (one page)
- `DECISIONS.md`: every design choice as chose / rejected / why
- `traces/<run_id>.jsonl`: one log per run (gitignored; cleaned samples go in `examples/`)

Data: the NYC Taxi & Limousine Commission's public yellow-taxi trip records for January 2024
(Parquet) and its taxi-zone lookup table (CSV).
