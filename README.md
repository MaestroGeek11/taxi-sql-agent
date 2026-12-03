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

1. The eval re-runs the agent's final SQL on a fresh read-only DuckDB connection, and runs the
   hand-written reference SQL for the same question.
2. "Same result" means:
   - the same number of rows;
   - every reference column appears in the agent's result (extra columns are fine, column
     names are ignored);
   - numbers are equal to the precision the agent reported (18.17 matches a reference of
     18.1734), and whole numbers must match exactly;
   - text is compared ignoring case and surrounding spaces;
   - row order is compared only when the question asks for a ranking.
3. An ambiguous question may list more than one acceptable reference query; matching any one
   of them passes.
4. A question marked unanswerable passes only if the agent declines. Answering it anyway fails.
5. The English sentence is logged but not graded; the result rows are.

## Run it (three commands)

Needs [uv](https://docs.astral.sh/uv/) (it fetches Python 3.12 if needed) and an Anthropic API
key. Tested on Windows 11.

```
git clone <repo-url> taxi-sql-agent && cd taxi-sql-agent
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

## Where things are

- `DESIGN.md`: architecture, tools, trace schema, repo layout (one page)
- `DECISIONS.md`: every design choice as chose / rejected / why
- `traces/<run_id>.jsonl`: one log per run (gitignored; cleaned samples go in `examples/`)

Data: the NYC Taxi & Limousine Commission's public yellow-taxi trip records for January 2024
(Parquet) and its taxi-zone lookup table (CSV).
