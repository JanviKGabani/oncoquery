"""Optional: copy the marts tables from DuckDB into Snowflake.

Usage (after `pip install snowflake-connector-python[pandas]` and setting SNOWFLAKE_*):

    python scripts/load_snowflake.py

Then run the app or evals with DB_BACKEND=snowflake. Give the app's Snowflake user a role
with USAGE on the database/schema and SELECT on its tables only.
"""

from __future__ import annotations

import logging
import os

import duckdb
import snowflake.connector
from snowflake.connector.pandas_tools import write_pandas

from oncoquery import config

logger = logging.getLogger(__name__)


def main() -> None:
    source = duckdb.connect(str(config.DUCKDB_PATH), read_only=True)
    tables = [
        r[0]
        for r in source.execute(
            "select table_name from information_schema.tables "
            "where table_schema = 'marts' and table_type = 'BASE TABLE'"
        ).fetchall()
    ]
    con = snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        role=os.getenv("SNOWFLAKE_LOADER_ROLE", os.getenv("SNOWFLAKE_ROLE")),
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
        database=os.getenv("SNOWFLAKE_DATABASE", "ONCOQUERY"),
    )
    con.cursor().execute("create schema if not exists MARTS")
    for table in tables:
        frame = source.execute(f"select * from marts.{table}").df()
        frame.columns = [c.upper() for c in frame.columns]
        write_pandas(
            con, frame, table.upper(), schema="MARTS", auto_create_table=True, overwrite=True
        )
        logger.info("Loaded %s (%d rows)", table, len(frame))
    con.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
