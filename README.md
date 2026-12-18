# OncoQuery

**An evaluated conversational analytics assistant for cancer-center operations.**
A clinic manager asks a question in plain English ("What was the no-show rate last month?").
OncoQuery writes one SQL query, runs it on a read-only connection, answers, and shows the SQL
and the metric definition it used. Answers it isn't sure about are marked **Needs review**.
A 50-question test set measures how often it is right, with and without documented metric
definitions (a semantic layer).

> **All data is synthetic.** Patients come from [Synthea](https://github.com/synthetichealth/synthea).
> Clinics, infusion appointments and pharmacy orders are simulated. No real patient data is
> used anywhere in this project.

**Live app:** [oncoquery.streamlit.app](https://oncoquery.streamlit.app) · **Tableau dashboard:** _link added after publishing_

<!-- Screenshots: add after deployment, e.g. docs/screenshots/ask.png, evaluation.png, readiness.png -->
_Screenshots: coming after deployment._

## Evaluation results

<!-- EVAL_RESULTS:START -->
_No evaluation run has been saved yet, so there are no accuracy numbers to report. Run `python -m oncoquery.evals run`, then `python scripts/update_readme_results.py`._
<!-- EVAL_RESULTS:END -->

This block is generated from `evals/results/*.csv` by `scripts/update_readme_results.py`;
no number in it is typed by hand. The question set and hand-checked answers are in
[docs/eval_questions.md](docs/eval_questions.md).

| Question type | Count | What it tests |
|---|---|---|
| Simple lookup | 7 | one table, one filter |
| Aggregation | 10 | rates, averages, medians |
| Time filter | 10 | "last month", "last quarter", date ranges |
| Join | 8 | metrics across clinics, patients and orders |
| Ambiguous term | 7 | "wait time", "utilization": needs the definition |
| Unanswerable | 8 | must decline or flag, never guess |

## How it works

```mermaid
flowchart LR
    Q[Question] --> LLM[Claude writes one SELECT<br/>using metric definitions]
    LLM --> G[Guardrails: single SELECT,<br/>allowed tables, row limit]
    G --> DB[(DuckDB marts<br/>read-only)]
    DB --> A[Answer + SQL + definition<br/>+ Needs review flag]
    G -- error --> R[One retry with the error] --> G
```

1. **Data:** Synthea generates 10,128 patients; a seeded simulation adds 6 infusion
   clinics, 7,763 appointments and 19,587 pharmacy orders, with known data-quality
   issues injected on purpose ([assumptions](docs/simulation_assumptions.md)).
2. **Data readiness:** 31 rule checks profile the raw tables and find every injected
   issue ([report](docs/data_readiness_report.md)).
3. **Semantic layer:** a dbt project cleans the data and defines 10 operational metrics
   (no-show rate, infusion wait time, chair utilization, pharmacy turnaround, …), each with
   a written definition, formula and synonyms ([definitions](docs/semantic_layer.md)).
4. **Assistant:** Claude turns the question into SQL with structured outputs. `sqlglot`
   guardrails allow only a single SELECT on the documented `marts` tables and add a row
   limit; the connection is read-only. A failed query gets one automatic correction.
5. **Review flag:** an answer is marked **Needs review** when the query had to be corrected,
   the question uses a term with no definition, more than 3 tables were joined, or nothing
   came back.
6. **Evaluation:** every question runs with and without the definitions; results are
   compared on values (order- and name-insensitive), and failures are categorized.

**Stack:** Python 3.11 · DuckDB · dbt-duckdb · Anthropic API (Claude) · sqlglot · pydantic
· Streamlit · Plotly · Synthea · pytest (optional Snowflake backend).

## Run it locally

```bash
git clone https://github.com/JanviKGabani/oncoquery.git
cd oncoquery
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app/Home.py
```

The database (`data/oncoquery.duckdb`) is in the repo, so the app runs straight away. Without
an API key the app works in demo mode: every page renders, and the example questions show
reference answers (the test set's hand-checked SQL run on the data, labeled as not
AI-generated). To ask your own questions, copy `.env.example` to `.env` and
set `ANTHROPIC_API_KEY`.

Ask from the command line:

```bash
python -m oncoquery.assistant "What was the no-show rate last month?"
python -m oncoquery.assistant "What was the no-show rate last month?" --no-semantic
```

Run the evaluation (about 100 API calls) and refresh the README table:

```bash
python -m oncoquery.evals run --config both
python scripts/update_readme_results.py
```

### Rebuild everything from scratch

Needs Java 17 for Synthea. With conda:

```bash
conda create -y -p ./.conda -c conda-forge python=3.11 openjdk=17
./.conda/bin/pip install -r requirements-dev.txt
./.conda/bin/jupyter nbconvert --to notebook --execute notebooks/01_generate_data.ipynb
cd dbt_project && ../.conda/bin/dbt build --profiles-dir . && cd ..
./.conda/bin/python -m oncoquery.semantic          # export definitions to oncoquery/metrics.yaml
./.conda/bin/jupyter nbconvert --to notebook --execute notebooks/02_data_readiness.ipynb
```

Everything is seeded (`SEED = 42`, fixed "today" of 2026-12-01), so a rebuild produces the
same data.

## Run it in Colab

| Notebook | What it does |
|---|---|
| [01_generate_data](https://colab.research.google.com/github/JanviKGabani/oncoquery/blob/main/notebooks/01_generate_data.ipynb) | Synthea + simulation → DuckDB |
| [02_data_readiness](https://colab.research.google.com/github/JanviKGabani/oncoquery/blob/main/notebooks/02_data_readiness.ipynb) | profiling and rule checks |
| [03_run_evals](https://colab.research.google.com/github/JanviKGabani/oncoquery/blob/main/notebooks/03_run_evals.ipynb) | runs the test set; add `ANTHROPIC_API_KEY` as a Colab secret first |

Each notebook clones the repo and installs dependencies in its first cell.

## Tests and code quality

```bash
pip install -r requirements-dev.txt
pytest            # guardrails, scoring, semantic loader, simulation, readiness, app pages
ruff check . && black --check .
```

Tests never call the API: the assistant is tested with a fake client, and an "oracle" run
feeds the golden SQL through the real pipeline to check that all 50 expected answers pass
the scorer.

## Project layout

```
oncoquery/        package: simulation, readiness checks, semantic layer, guardrails, LLM, evals
dbt_project/      staging views and metric marts with definitions in schema.yml
app/              Streamlit app (Ask, Evaluation, Data Readiness, How to use, About)
evals/            questions.yaml (50 questions) and results/ (saved runs)
notebooks/        data generation, data readiness, eval runs (Colab-ready)
scripts/          Tableau export, README results, demo-answer cache, Snowflake loader
tableau/          flat CSVs for the Tableau Public dashboard
docs/             assumptions, readiness report, semantic layer, user guide, deploy, lessons
```

## Limitations

- **Synthetic data.** Synthea patients and simulated operations follow the rules written
  into the simulation, so real clinic data will have patterns and problems this data does not.
- **Narrow scope.** Only infusion appointments, pharmacy orders, clinics and diagnoses.
  Questions about staffing, costs, satisfaction or individual clinicians are declined.
- **One query per question.** No follow-up questions or conversation memory.
- **The review flag is rule-based.** It catches retries, unknown terms, wide joins and empty
  results; a wrong answer that looks normal can still pass unflagged. The evaluation
  measures how often that happens.
- **50 questions is a small test set**, written by the same person who wrote the
  definitions, so it can share their blind spots.
- **Fixed "today".** Relative dates ("last month") are anchored to 2026-12-01 so answers are
  reproducible.

## Next steps

- Run the evaluation on more models and effort levels, and track cost per correct answer.
- Grow the test set with questions written by clinic managers.
- Add follow-up questions ("and for Northshore?") with the previous SQL as context.
- Point the same dbt models at Snowflake (the loader is in `scripts/load_snowflake.py`).

## Docs

- [User guide for clinic managers](docs/user_guide.md)
- [Simulation assumptions](docs/simulation_assumptions.md)
- [Data readiness report](docs/data_readiness_report.md)
- [Semantic layer: fixes and metric definitions](docs/semantic_layer.md)
- [Evaluation questions and expected answers](docs/eval_questions.md)
- [Deploying to Streamlit Community Cloud](docs/deploy.md)
- [Lessons learned](docs/lessons_learned.md)
- [Tableau exports](tableau/README.md)
