"""Build data/oncoquery.duckdb from Synthea CSVs plus the simulated operations layer.

Run after Synthea has written CSVs to data/raw/synthea/csv:

    python -m oncoquery.build_db

Outputs:
- data/simulated_raw/*.csv     uncleaned simulated tables (committed, reusable)
- data/_private/injection_log.json   what was damaged on purpose (never shown to the LLM)
- data/oncoquery.duckdb        everything loaded into the `raw` schema
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import duckdb
import pandas as pd

from oncoquery import config
from oncoquery.simulate import classify_cancer, inject_issues, simulate_operations

logger = logging.getLogger(__name__)

SYNTHEA_TABLES = [
    "patients",
    "encounters",
    "conditions",
    "medications",
    "procedures",
    "providers",
    "organizations",
]

# Direct identifiers are dropped even though they are synthetic: the assistant has no need
# for them, and it keeps the database in the habit of "minimum necessary" data.
PATIENT_COLUMNS_DROPPED = [
    "SSN",
    "DRIVERS",
    "PASSPORT",
    "PREFIX",
    "FIRST",
    "MIDDLE",
    "LAST",
    "SUFFIX",
    "MAIDEN",
    "ADDRESS",
    "LAT",
    "LON",
]

CLINICAL_HISTORY_START = "2022-12-01"

# A condition counts as cancer if it names a malignancy; suspected, benign, in-situ and
# history-of conditions are excluded.
CANCER_INCLUDE = (
    r"malignant|carcinoma|leukemia|lymphoma|non-small cell|small cell|neoplasm of prostate"
)
CANCER_EXCLUDE = r"suspected|benign|in situ|history of"


def build_cohort(con: duckdb.DuckDBPyConnection, csv_dir: Path) -> pd.DataFrame:
    """Return one row per oncology patient alive at some point in the operations window.

    The diagnosis date and cancer type come from the patient's first cancer condition.
    """
    cohort = con.execute(f"""
        with cancer as (
            select patient, description, start,
                   row_number() over (partition by patient order by start, description) as rn
            from read_csv_auto('{csv_dir / "conditions.csv"}')
            where regexp_matches(lower(description), '{CANCER_INCLUDE}')
              and not regexp_matches(lower(description), '{CANCER_EXCLUDE}')
        )
        select c.patient as patient_id, c.description as description, c.start as diagnosis_date,
               p.deathdate as death_date
        from cancer c
        join read_csv_auto('{csv_dir / "patients.csv"}') p on p.id = c.patient
        where c.rn = 1
          and c.start <= date '{config.AS_OF_DATE}'
          and (p.deathdate is null or p.deathdate >= date '{config.OPS_WINDOW_START}')
        order by patient_id
        """).df()
    cohort["cancer_type"] = cohort["description"].map(classify_cancer)
    cohort["diagnosis_date"] = pd.to_datetime(cohort["diagnosis_date"]).dt.date
    cohort["death_date"] = pd.to_datetime(cohort["death_date"]).dt.date
    return cohort


def _load_synthea(con: duckdb.DuckDBPyConnection, csv_dir: Path, cohort_ids: list[str]) -> None:
    """Load Synthea tables into raw.*, lower-casing columns.

    To keep the committed database under 50 MB, the large clinical tables are limited to
    oncology-cohort patients, and encounters/medications/procedures to the last 4 years.
    Conditions keep full history so first-diagnosis dates stay correct. Patients,
    providers and organizations are kept whole.
    """
    con.register("cohort_ids", pd.DataFrame({"patient_id": cohort_ids}))
    for table in SYNTHEA_TABLES:
        path = csv_dir / f"{table}.csv"
        cols = con.execute(f"select * from read_csv_auto('{path}') limit 0").df().columns
        keep = [c for c in cols if not (table == "patients" and c in PATIENT_COLUMNS_DROPPED)]
        select_list = ", ".join(f'"{c}" as {c.lower()}' for c in keep)
        where = ""
        if table in ("encounters", "conditions", "medications", "procedures"):
            where = "where patient in (select patient_id from cohort_ids)"
        if table in ("encounters", "medications", "procedures"):
            where += f" and start >= date '{CLINICAL_HISTORY_START}'"
        con.execute(
            f"create or replace table raw.{table} as "
            f"select {select_list} from read_csv_auto('{path}') {where}"
        )


def build(csv_dir: Path = config.SYNTHEA_CSV_DIR, db_path: Path = config.DUCKDB_PATH) -> dict:
    """Run the whole Phase 1 build and return a summary of row counts and injected issues."""
    if not (csv_dir / "patients.csv").exists():
        raise FileNotFoundError(f"Synthea CSVs not found in {csv_dir}. Run notebook 01 first.")

    scratch = duckdb.connect()
    cohort = build_cohort(scratch, csv_dir)
    logger.info("Oncology cohort: %d patients", len(cohort))

    clean = simulate_operations(cohort)
    damaged, log = inject_issues(clean)

    config.SIMULATED_RAW_DIR.mkdir(parents=True, exist_ok=True)
    for name, frame in damaged.items():
        frame.to_csv(config.SIMULATED_RAW_DIR / f"{name}.csv", index=False)
    config.PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    config.INJECTION_LOG_PATH.write_text(json.dumps(log, indent=2, default=str))

    db_path.unlink(missing_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute("create schema raw")
    _load_synthea(con, csv_dir, cohort["patient_id"].tolist())
    for name in damaged:
        path = config.SIMULATED_RAW_DIR / f"{name}.csv"
        con.execute(f"create table raw.{name} as select * from read_csv_auto('{path}')")
    con.execute("checkpoint")

    counts = {
        t: con.execute(f"select count(*) from raw.{t}").fetchall()[0][0]
        for (t,) in con.execute(
            "select table_name from information_schema.tables where table_schema='raw' "
            "order by table_name"
        ).fetchall()
    }
    con.close()
    return {
        "cohort_patients": len(cohort),
        "cohort_by_type": cohort["cancer_type"].value_counts().to_dict(),
        "row_counts": counts,
        "db_size_mb": round(db_path.stat().st_size / 1e6, 1),
        "issues": {i["issue"]: i["count"] for i in log["issues"]},
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    summary = build()
    logger.info("Build summary:\n%s", json.dumps(summary, indent=2))
