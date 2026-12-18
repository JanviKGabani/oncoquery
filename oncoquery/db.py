"""Database access: read-only connection, query runner, schema description.

DuckDB is the default backend. Snowflake is optional (DB_BACKEND=snowflake); it needs
snowflake-connector-python and SNOWFLAKE_* environment variables, and should use a role
that only has SELECT on the marts schema.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import duckdb
import pandas as pd

from oncoquery import config

logger = logging.getLogger(__name__)


class QueryError(Exception):
    """The database rejected or failed to run a query."""


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str


@lru_cache(maxsize=1)
def _duckdb_connection() -> duckdb.DuckDBPyConnection:
    # read_only=True is the hard guarantee: DuckDB refuses any write on this connection,
    # even if a statement slipped past the SQL guardrails.
    return duckdb.connect(str(config.DUCKDB_PATH), read_only=True)


def _snowflake_connection() -> Any:
    import snowflake.connector  # optional dependency

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        role=os.getenv("SNOWFLAKE_ROLE"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE"),
        database=os.getenv("SNOWFLAKE_DATABASE", "ONCOQUERY"),
    )


def sql_dialect() -> str:
    """sqlglot dialect name for the active backend."""
    return "snowflake" if config.DB_BACKEND == "snowflake" else "duckdb"


def run_query(sql: str) -> pd.DataFrame:
    """Run a (pre-validated) SELECT and return the result as a DataFrame.

    Raises:
        QueryError: with the database's message, so it can be shown to the LLM for a retry.
    """
    if config.DB_BACKEND == "snowflake":
        con = _snowflake_connection()
        try:
            cur = con.cursor()
            cur.execute(sql)
            return cur.fetch_pandas_all()
        except Exception as exc:  # connector raises many error classes
            raise QueryError(str(exc)) from exc
        finally:
            con.close()

    # A cursor per query keeps concurrent Streamlit sessions from sharing result state.
    cur = _duckdb_connection().cursor()
    try:
        return cur.execute(sql).df()
    except duckdb.Error as exc:
        raise QueryError(str(exc).split("\n")[0]) from exc
    finally:
        cur.close()


def describe_schema(schemas: tuple[str, ...] = config.ALLOWED_SCHEMAS) -> dict[str, list[Column]]:
    """Return {"schema.table": [Column, ...]} for every table in the allowed schemas."""
    placeholders = ", ".join(f"'{s}'" for s in schemas)
    frame = run_query(
        "select table_schema, table_name, column_name, data_type "
        "from information_schema.columns "
        f"where lower(table_schema) in ({placeholders}) "
        "order by table_schema, table_name, ordinal_position"
    )
    frame.columns = [c.lower() for c in frame.columns]
    tables: dict[str, list[Column]] = {}
    for row in frame.itertuples(index=False):
        key = f"{row.table_schema}.{row.table_name}".lower()
        tables.setdefault(key, []).append(Column(row.column_name.lower(), row.data_type))
    return tables


def schema_prompt_text(tables: dict[str, list[Column]]) -> str:
    """Compact table/column listing for the prompt (names and types only, no meaning)."""
    lines = []
    for table, columns in tables.items():
        cols = ", ".join(f"{c.name} {c.data_type}" for c in columns)
        lines.append(f"{table}({cols})")
    return "\n".join(lines)
