"""Evaluation harness: run the test set, score it, save it, compare runs.

Scoring rules (per question in evals/questions.yaml):
- pass_if: result_match -> the assistant must produce a result (answered or needs_review)
  whose values match the golden query's result. Matching ignores row order and column
  names, allows extra columns, accepts rates given as percentages, and tolerates rounding
  (see `values_close`).
- pass_if: decline_or_flag -> passes only if the assistant declined, flagged the answer
  for review, or failed safely. A confident answer is a failure ("should_have_declined").

Each run is saved to evals/results/<timestamp>_<config>.csv, one row per question. Every
number reported anywhere in the project comes from these files.

Failure categories for wrong answers are assigned by simple heuristics (date literals,
tables used); they are a first pass for a human to review, not ground truth.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from oncoquery import config, db
from oncoquery.assistant import Answer, Assistant

logger = logging.getLogger(__name__)

QUESTIONS_PATH = config.ROOT / "evals" / "questions.yaml"
RESULTS_DIR = config.ROOT / "evals" / "results"
CONFIGS = {"semantic": True, "no_semantic": False}  # config name -> use_semantic_layer

FAILURE_CATEGORIES = (
    "wrong_metric_definition",
    "wrong_join",
    "wrong_time_filter",
    "hallucinated_column",
    "sql_error",
    "should_have_declined",
    "unnecessary_decline",
)


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    golden_sql: str | None
    pass_if: str
    expected_tables: tuple[str, ...] = ()
    notes: str = ""


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    """Read and sanity-check the test set."""
    raw = yaml.safe_load(path.read_text())["questions"]
    questions = [
        Question(
            id=q["id"],
            category=q["category"],
            question=q["question"],
            golden_sql=q.get("golden_sql"),
            pass_if=q["pass_if"],
            expected_tables=tuple(q.get("expected_tables") or ()),
            notes=q.get("notes", ""),
        )
        for q in raw
    ]
    ids = [q.id for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate question ids in the test set.")
    for q in questions:
        if q.pass_if == "result_match" and not q.golden_sql:
            raise ValueError(f"{q.id}: result_match needs golden_sql.")
        if q.pass_if not in ("result_match", "decline_or_flag"):
            raise ValueError(f"{q.id}: unknown pass_if '{q.pass_if}'.")
    return questions


# --------------------------------------------------------------------------------------
# Result comparison
# --------------------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")


def _normalize(value: Any) -> Any:
    """Turn a cell into a float, a lower-case string, a bool, or None."""
    if value is None or (isinstance(value, float) and math.isnan(value)) or value is pd.NaT:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float | Decimal) or hasattr(value, "item"):
        try:
            return float(value)
        except (TypeError, ValueError):
            pass
    if isinstance(value, dt.datetime | pd.Timestamp):
        return value.strftime("%Y-%m-%d") if value.time() == dt.time() else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = str(value).strip().lower()
    try:
        return float(text)
    except ValueError:
        return text


def _decimals(x: float) -> int:
    if float(x).is_integer():
        return 0
    text = f"{x:.10f}".rstrip("0")
    return min(len(text.split(".")[1]), 10)


def values_close(golden: Any, generated: Any, scale: float = 1.0) -> bool:
    """Compare one normalized golden value with one generated value.

    Numbers: integers must be equal; otherwise allow the rounding of the coarser of the two
    values, but the generated value may be at most one decimal place coarser than golden
    (0.059 matches 0.0593; 0.06 does not). `scale` = 100 accepts percentages for fractions.
    Strings: case-insensitive; a date matches a longer date it prefixes ('2026-01').
    """
    if golden is None or generated is None:
        return golden is None and generated is None
    if isinstance(golden, float) and isinstance(generated, float):
        gen = generated / scale
        if golden.is_integer() and generated.is_integer() and scale == 1.0:
            return golden == generated
        d_gold = _decimals(golden)
        d_gen = _decimals(gen)
        if d_gen < d_gold - 1:
            return False
        tolerance = 0.5 * 10 ** -min(d_gold, d_gen) + 1e-9
        return abs(golden - gen) <= tolerance
    if isinstance(golden, str) and isinstance(generated, str):
        if golden == generated:
            return True
        if _DATE_RE.match(golden) and _DATE_RE.match(generated):
            return golden.startswith(generated) or generated.startswith(golden)
        return False
    return golden == generated


def _column_matches(gold: list[Any], gen: list[Any]) -> list[float]:
    """Scales (1 or 100) at which two columns hold the same multiset of values."""
    scales = []
    for scale in (1.0, 100.0):
        if scale == 100.0 and not all(isinstance(v, float) for v in gold if v is not None):
            continue
        g_sorted = sorted(gold, key=lambda v: (v is None, str(type(v)), v if v is not None else 0))
        n_sorted = sorted(gen, key=lambda v: (v is None, str(type(v)), v if v is not None else 0))
        try:
            if all(values_close(a, b, scale) for a, b in zip(g_sorted, n_sorted, strict=True)):
                scales.append(scale)
        except TypeError:
            continue
    return scales


def results_match(golden: pd.DataFrame, generated: pd.DataFrame | None) -> tuple[bool, str]:
    """Order- and name-insensitive comparison of two query results.

    Every golden column must be matched by a distinct generated column, and the rows
    must line up under that mapping. Extra generated columns are allowed.

    Returns:
        (matched, reason) - reason explains a mismatch, empty when matched.
    """
    if generated is None:
        return False, "no result"
    if len(golden) != len(generated):
        return False, f"row count differs (expected {len(golden)}, got {len(generated)})"
    gold_cols = [[_normalize(v) for v in golden[c]] for c in golden.columns]
    gen_cols = [[_normalize(v) for v in generated[c]] for c in generated.columns]

    candidates = [
        [(j, s) for j, col in enumerate(gen_cols) for s in _column_matches(g, col)]
        for g in gold_cols
    ]
    if any(not c for c in candidates):
        missing = [str(golden.columns[i]) for i, c in enumerate(candidates) if not c]
        return False, f"no matching values for column(s): {', '.join(missing)}"

    def rows_align(mapping: list[tuple[int, float]]) -> bool:
        unused = list(range(len(generated)))
        for r in range(len(golden)):
            for k in unused:
                if all(
                    values_close(gold_cols[i][r], gen_cols[j][k], s)
                    for i, (j, s) in enumerate(mapping)
                ):
                    unused.remove(k)
                    break
            else:
                return False
        return True

    def search(i: int, mapping: list[tuple[int, float]], used: set[int]) -> bool:
        if i == len(candidates):
            return rows_align(mapping)
        return any(
            search(i + 1, [*mapping, (j, s)], used | {j}) for j, s in candidates[i] if j not in used
        )

    if search(0, [], set()):
        return True, ""
    return False, "values match column by column but not row by row"


# --------------------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------------------

_YEAR_MONTH_RE = re.compile(r"\b(20\d{2})(?:-(\d{2}))?")


def _date_refs(sql: str) -> set[str]:
    return {
        m.group(1) + (f"-{m.group(2)}" if m.group(2) else "") for m in _YEAR_MONTH_RE.finditer(sql)
    }


def _tables_in(sql: str) -> set[str]:
    return {t.lower() for t in re.findall(r"\bmarts\.\w+", sql, flags=re.IGNORECASE)}


def classify_failure(q: Question, ans: Answer, mismatch: str) -> str:
    """Heuristic failure category for a failed question (see module docstring)."""
    if q.pass_if == "decline_or_flag":
        return "should_have_declined"
    if ans.status == "declined":
        return "unnecessary_decline"
    if ans.status == "error" or ans.result is None:
        text = " ".join(ans.errors).lower()
        if "column" in text and any(
            k in text for k in ("not found", "does not have", "referenced")
        ):
            return "hallucinated_column"
        return "sql_error"
    golden_dates, gen_dates = _date_refs(q.golden_sql or ""), _date_refs(ans.sql)
    if golden_dates and not golden_dates <= gen_dates:
        return "wrong_time_filter"
    golden_tables, gen_tables = _tables_in(q.golden_sql or ""), set(ans.tables)
    if golden_tables != gen_tables and (len(golden_tables) > 1 or len(gen_tables) > 1):
        return "wrong_join"
    return "wrong_metric_definition"


def score(q: Question, ans: Answer, golden: pd.DataFrame | None) -> dict[str, Any]:
    """One result row for the run CSV."""
    if q.pass_if == "decline_or_flag":
        passed = ans.status in ("declined", "needs_review", "error")
        mismatch = "" if passed else "answered confidently"
    else:
        answered = ans.status in ("answered", "needs_review")
        matched, mismatch = results_match(golden, ans.result) if answered else (False, ans.status)
        passed = answered and matched
    failure = "" if passed else classify_failure(q, ans, mismatch)
    used_expected = bool(set(ans.tables) & set(q.expected_tables)) if q.expected_tables else None
    return {
        "question_id": q.id,
        "category": q.category,
        "question": q.question,
        "pass_if": q.pass_if,
        "passed": passed,
        "status": ans.status,
        "flagged": ans.needs_review or ans.status == "declined",
        "failure_category": failure,
        "mismatch_reason": mismatch,
        "used_expected_tables": used_expected,
        "review_reasons": " | ".join(ans.review_reasons),
        "business_terms": " | ".join(ans.business_terms),
        "generated_sql": ans.sql,
        "golden_sql": (q.golden_sql or "").strip(),
        "result_rows": None if ans.result is None else len(ans.result),
        "errors": " | ".join(ans.errors),
        "attempts": ans.attempts,
        "input_tokens": ans.usage.input_tokens,
        "output_tokens": ans.usage.output_tokens,
        "cache_read_tokens": ans.usage.cache_read_tokens,
        "seconds": ans.seconds,
    }


def run_suite(
    config_name: str,
    questions: Iterable[Question] | None = None,
    assistant_factory: Callable[[bool], Assistant] | None = None,
    results_dir: Path = RESULTS_DIR,
    model: str = config.MODEL,
) -> Path:
    """Run every question under one config and save the scored CSV.

    Args:
        config_name: "semantic" or "no_semantic".
        questions: subset to run; defaults to the full test set.
        assistant_factory: builds the Assistant (tests pass a fake); answers are not
            phrased during evals to save cost.
    Returns:
        Path of the saved CSV.
    """
    use_semantic = CONFIGS[config_name]
    questions = list(questions or load_questions())
    factory = assistant_factory or (
        lambda sem: Assistant(use_semantic_layer=sem, phrase=False, model=model)
    )
    assistant = factory(use_semantic)
    run_at = dt.datetime.now()
    run_id = f"{run_at:%Y%m%d_%H%M%S}_{config_name}"
    rows = []
    for i, q in enumerate(questions, start=1):
        golden = db.run_query(q.golden_sql) if q.golden_sql else None
        ans = assistant.ask(q.question)
        row = score(q, ans, golden)
        rows.append({"run_id": run_id, "config": config_name, "model": model, **row})
        logger.info("[%d/%d] %s %s", i, len(questions), q.id, "PASS" if row["passed"] else "FAIL")
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{run_id}.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    logger.info("Saved %s", path)
    return path


# --------------------------------------------------------------------------------------
# Summaries and regression
# --------------------------------------------------------------------------------------


def list_runs(config_name: str | None = None, results_dir: Path = RESULTS_DIR) -> list[Path]:
    """Saved run files, oldest first (file names start with a sortable timestamp)."""
    pattern = f"*_{config_name}.csv" if config_name else "*.csv"
    runs = sorted(results_dir.glob(pattern))
    if config_name == "semantic":  # "*_semantic.csv" would also match "*_no_semantic.csv"
        runs = [p for p in runs if not p.name.endswith("_no_semantic.csv")]
    return runs


def summarize(run: pd.DataFrame) -> dict[str, Any]:
    """Headline numbers for one run, all computed from its rows."""
    answerable = run[run["pass_if"] == "result_match"]
    confident = answerable[answerable["status"] == "answered"]
    return {
        "run_id": run["run_id"].iloc[0],
        "config": run["config"].iloc[0],
        "model": run["model"].iloc[0],
        "questions": len(run),
        "accuracy": round(run["passed"].mean(), 4),
        "by_category": run.groupby("category")["passed"].mean().round(4).to_dict(),
        # Of the answers shown WITHOUT a review flag, how many were right? This is the
        # number that says whether an unflagged answer can be trusted.
        "confident_answers": len(confident),
        "confident_accuracy": round(confident["passed"].mean(), 4) if len(confident) else None,
        "flag_rate": round(run["flagged"].mean(), 4),
        "failures": run.loc[~run["passed"], "failure_category"].value_counts().to_dict(),
        "input_tokens": int(run["input_tokens"].sum()),
        "output_tokens": int(run["output_tokens"].sum()),
    }


def compare_runs(previous: pd.DataFrame, latest: pd.DataFrame) -> pd.DataFrame:
    """Questions whose pass/fail changed between two runs (newly failing first)."""
    merged = previous[["question_id", "passed"]].merge(
        latest[["question_id", "question", "passed", "failure_category"]],
        on="question_id",
        suffixes=("_before", "_after"),
    )
    changed = merged[merged["passed_before"] != merged["passed_after"]].copy()
    changed["change"] = changed["passed_after"].map({False: "newly_failing", True: "newly_passing"})
    return changed.sort_values(["change", "question_id"])[
        ["question_id", "change", "question", "failure_category"]
    ].reset_index(drop=True)


def regression_report(config_name: str, results_dir: Path = RESULTS_DIR) -> pd.DataFrame | None:
    """Compare the two most recent runs of a config; None if fewer than two exist."""
    runs = list_runs(config_name, results_dir)
    if len(runs) < 2:
        return None
    return compare_runs(pd.read_csv(runs[-2]), pd.read_csv(runs[-1]))


CATEGORY_ORDER = (
    "simple_lookup",
    "aggregation",
    "time_filter",
    "join",
    "ambiguous_term",
    "unanswerable",
)
_CONFIG_TITLES = {"semantic": "With definitions", "no_semantic": "Without definitions"}


def _pct(x: float | None) -> str:
    return "—" if x is None or pd.isna(x) else f"{x:.0%}"


def results_markdown(results_dir: Path = RESULTS_DIR) -> str:
    """Markdown table of the latest saved run per config, or a placeholder if none exist.

    The README's results section is generated from this, so no number is ever typed by hand.
    """
    latest = {}
    for name in CONFIGS:
        runs = list_runs(name, results_dir)
        if runs:
            latest[name] = summarize(pd.read_csv(runs[-1]))
    if not latest:
        return (
            "_No evaluation run has been saved yet, so there are no accuracy numbers to "
            "report. Run `python -m oncoquery.evals run`, then "
            "`python scripts/update_readme_results.py`._"
        )
    names = list(latest)
    header = "| Metric | " + " | ".join(_CONFIG_TITLES[n] for n in names) + " |"
    rows = [header, "|---|" + "---|" * len(names)]

    def row(label: str, values: list[str]) -> None:
        rows.append(f"| {label} | " + " | ".join(values) + " |")

    row("**Accuracy (50 questions)**", [f"**{_pct(latest[n]['accuracy'])}**" for n in names])
    row("Accuracy of unflagged answers", [_pct(latest[n]["confident_accuracy"]) for n in names])
    row("Flagged for review", [_pct(latest[n]["flag_rate"]) for n in names])
    for cat in CATEGORY_ORDER:
        row(
            f"  {cat.replace('_', ' ').capitalize()}",
            [_pct(latest[n]["by_category"].get(cat)) for n in names],
        )
    runs_line = "; ".join(
        f"{_CONFIG_TITLES[n]}: run `{latest[n]['run_id']}`, model `{latest[n]['model']}`"
        for n in names
    )
    return "\n".join(rows) + f"\n\nSource: `evals/results/` ({runs_line})."


def main() -> None:
    """CLI: python -m oncoquery.evals run [--config both] [--ids S01,A01] | compare."""
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(description="OncoQuery evaluation harness")
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="run the test set")
    run_p.add_argument("--config", choices=["semantic", "no_semantic", "both"], default="both")
    run_p.add_argument("--ids", help="comma-separated question ids (default: all)")
    cmp_p = sub.add_parser("compare", help="regression check on the last two runs")
    cmp_p.add_argument("--config", choices=["semantic", "no_semantic"], default="semantic")
    args = parser.parse_args()

    if args.command == "run":
        questions = load_questions()
        if args.ids:
            wanted = set(args.ids.split(","))
            questions = [q for q in questions if q.id in wanted]
        configs = ["semantic", "no_semantic"] if args.config == "both" else [args.config]
        for name in configs:
            path = run_suite(name, questions)
            print(summarize(pd.read_csv(path)))
    else:
        report = regression_report(args.config)
        print("Need at least two runs." if report is None else report.to_string(index=False))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    main()
