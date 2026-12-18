"""Write flat CSVs to tableau/ for a hand-built Tableau Public dashboard.

All data is synthetic. Eval results are exported only if a real run exists in evals/results.

Usage: python scripts/export_tableau.py
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oncoquery import config, evals, readiness  # noqa: E402

log = logging.getLogger(__name__)
OUT_DIR = ROOT / "tableau"

# One row per clinic-month: the metric marts joined on their shared grain, so Tableau
# needs no joins. Rates stay as fractions; format them as % in Tableau.
CLINIC_MONTH_SQL = """
select
    n.month, n.clinic_id, n.clinic_name,
    n.expected_visits, n.no_shows, n.no_show_rate,
    w.visits_measured as wait_visits_measured, w.avg_wait_minutes,
    w.median_wait_minutes, w.p90_wait_minutes,
    u.chairs_available, u.chair_utilization,
    p.orders_measured as pharmacy_orders_measured, p.avg_turnaround_minutes,
    o.completed_visits, o.on_time_starts, o.on_time_start_rate
from marts.metric_no_show_rate n
left join marts.metric_infusion_wait_time w using (month, clinic_id)
left join marts.metric_chair_utilization u using (month, clinic_id)
left join marts.metric_pharmacy_turnaround p using (month, clinic_id)
left join marts.metric_on_time_start_rate o using (month, clinic_id)
order by n.month, n.clinic_id
"""

EXPORTS = {
    "infusion_visits.csv": "select * from marts.fct_infusion_visits order by scheduled_start",
    "pharmacy_orders.csv": "select * from marts.fct_pharmacy_orders order by order_time",
    "clinic_month_metrics.csv": CLINIC_MONTH_SQL,
    "new_patients_by_month.csv": (
        "select * from marts.metric_new_oncology_patients order by month, cancer_type"
    ),
    "clinics.csv": "select * from marts.dim_clinics order by clinic_id",
}


def export_marts(con, out_dir: Path) -> dict[str, int]:
    """Run each export query and write it as CSV. Returns row counts by file."""
    counts = {}
    for name, sql in EXPORTS.items():
        df = con.execute(sql).df()
        df.to_csv(out_dir / name, index=False)
        counts[name] = len(df)
    return counts


def export_readiness(con, out_dir: Path) -> int:
    """Rule-check results from the raw (pre-cleaning) tables."""
    checks = readiness.run_checks(con).drop(columns=["offending_ids"], errors="ignore")
    checks.to_csv(out_dir / "readiness_checks.csv", index=False)
    return len(checks)


def export_evals(out_dir: Path) -> int:
    """Concatenate saved eval runs, if any. Never writes placeholder numbers."""
    runs = evals.list_runs()
    target = out_dir / "eval_results.csv"
    if not runs:
        target.unlink(missing_ok=True)
        return 0
    df = pd.concat([pd.read_csv(p) for p in runs], ignore_index=True)
    df.to_csv(target, index=False)
    return len(df)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    OUT_DIR.mkdir(exist_ok=True)
    con = readiness.connect(str(config.DUCKDB_PATH))
    for name, n in export_marts(con, OUT_DIR).items():
        log.info("%-28s %8d rows", name, n)
    log.info("%-28s %8d rows", "readiness_checks.csv", export_readiness(con, OUT_DIR))
    n_eval = export_evals(OUT_DIR)
    log.info("%-28s %8s", "eval_results.csv", n_eval or "skipped (no saved runs)")


if __name__ == "__main__":
    main()
