"""Project-wide paths and constants.

Everything that affects reproducibility (seed, as-of date, window) lives here so the
notebooks, the data build, and the eval harness all agree.
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SYNTHEA_CSV_DIR = RAW_DIR / "synthea" / "csv"
SIMULATED_RAW_DIR = DATA_DIR / "simulated_raw"
PRIVATE_DIR = DATA_DIR / "_private"  # never read by the assistant
INJECTION_LOG_PATH = PRIVATE_DIR / "injection_log.json"
DUCKDB_PATH = Path(os.getenv("ONCOQUERY_DUCKDB_PATH", DATA_DIR / "oncoquery.duckdb"))

SEED = 42

# Fixed "today" for the whole project. Relative questions ("last month") are answered
# against this date so golden SQL and old eval runs stay valid forever.
AS_OF_DATE = date(2026, 11, 30)

# The simulated operations layer covers 24 full months ending on AS_OF_DATE.
OPS_WINDOW_START = date(2024, 12, 1)

SYNTHEA_VERSION = "v4.0.0"
SYNTHEA_POPULATION = 8000
SYNTHEA_AGE_RANGE = "40-85"
SYNTHEA_STATE = "Massachusetts"

# --------------------------------------------------------------------------------------
# Assistant settings (override with environment variables or Streamlit secrets)
# --------------------------------------------------------------------------------------

# A small model is the default for cost; any model ID can be swapped in.
MODEL = os.getenv("ONCOQUERY_MODEL", "claude-haiku-5-5")
EFFORT = os.getenv("ONCOQUERY_EFFORT", "medium")  # low | medium | high | xhigh | max
DB_BACKEND = os.getenv("DB_BACKEND", "duckdb")  # duckdb | snowflake

# Only these schemas are visible to the assistant. raw and staging are never exposed.
ALLOWED_SCHEMAS = ("marts",)
DEFAULT_ROW_LIMIT = 1000  # added to any query without a LIMIT
REVIEW_TABLE_THRESHOLD = 3  # flag for review when a query touches more tables than this
