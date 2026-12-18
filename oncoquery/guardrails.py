"""SQL guardrails and human-review flags.

Generated SQL must pass `validate_sql` before it reaches the database:
1. It parses (sqlglot) as exactly one statement.
2. That statement is a query (SELECT / UNION / WITH ... SELECT); nothing that writes,
   attaches, copies, sets pragmas or loads extensions.
3. Every table it reads is on the allowlist (the marts schema); file-reading table
   functions such as read_csv() are rejected.
4. A LIMIT is added when missing, so a bad query can't pull a whole table into the app.

The DuckDB connection is also opened read-only, so these rules are the first line of
defense, not the only one.

`review_reasons` decides when an answer should be shown as "Needs review" instead of as
a confident answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from oncoquery import config

# Expression types that must never appear anywhere in the tree, even nested.
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Copy,
    exp.Attach,
    exp.Detach,
    exp.Pragma,
    exp.Set,
    exp.Command,
    exp.Use,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
)

# Function names (lower-case) that read files, the network, or engine state.
FORBIDDEN_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "parquet_scan",
    "csv_scan",
    "sniff_csv",
    "duckdb_settings",
    "getenv",
    "current_setting",
}


class GuardrailError(Exception):
    """Generated SQL broke a guardrail rule. The message is safe to show the LLM."""


@dataclass(frozen=True)
class ValidatedSQL:
    """SQL that passed every rule, ready to run."""

    sql: str
    tables: tuple[str, ...]
    limit_added: bool


def _function_names(tree: exp.Expression) -> set[str]:
    names = set()
    for func in tree.find_all(exp.Func):
        if isinstance(func, exp.Anonymous):
            names.add(str(func.this).lower())
        else:
            names.add(func.sql_name().lower())
    return names


def validate_sql(
    sql: str,
    allowed_tables: set[str],
    dialect: str = "duckdb",
    row_limit: int = config.DEFAULT_ROW_LIMIT,
) -> ValidatedSQL:
    """Check generated SQL against the guardrail rules.

    Args:
        sql: SQL text from the LLM.
        allowed_tables: fully qualified lower-case names, e.g. {"marts.dim_clinics"}.
        dialect: sqlglot dialect used to parse and re-render the SQL.
        row_limit: LIMIT added when the outer query has none.

    Returns:
        ValidatedSQL with the (possibly LIMIT-ed) SQL and the tables it reads.

    Raises:
        GuardrailError: describing the first rule that failed.
    """
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise GuardrailError("No SQL was generated.")
    try:
        statements = [s for s in sqlglot.parse(text, read=dialect) if s is not None]
    except ParseError as exc:
        raise GuardrailError(f"SQL could not be parsed: {str(exc).splitlines()[0]}") from exc

    if len(statements) != 1:
        raise GuardrailError(f"Expected exactly one statement, got {len(statements)}.")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise GuardrailError(f"Only SELECT queries are allowed (got {tree.key.upper()}).")
    for node_type in FORBIDDEN_NODES:
        if tree.find(node_type):
            raise GuardrailError(f"Statement type {node_type.__name__.upper()} is not allowed.")

    bad_funcs = _function_names(tree) & FORBIDDEN_FUNCTIONS
    if bad_funcs:
        raise GuardrailError(f"Function(s) not allowed: {', '.join(sorted(bad_funcs))}.")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    tables: set[str] = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # e.g. FROM read_csv('...') or FROM range(10): table functions are not allowed.
            raise GuardrailError(f"Table function not allowed: {table.sql(dialect=dialect)}.")
        name = table.name.lower()
        schema = table.db.lower()
        if not schema and name in cte_names:
            continue
        qualified = f"{schema}.{name}" if schema else name
        if qualified not in allowed_tables:
            allowed = ", ".join(sorted(allowed_tables))
            raise GuardrailError(
                f"Table '{qualified}' is not allowed. Use schema-qualified tables from: {allowed}."
            )
        tables.add(qualified)
    if not tables:
        raise GuardrailError("The query does not read any allowed table.")

    limit_added = tree.args.get("limit") is None
    if limit_added:
        tree = tree.limit(row_limit)
    return ValidatedSQL(tree.sql(dialect=dialect), tuple(sorted(tables)), limit_added)


# --------------------------------------------------------------------------------------
# Human-in-the-loop review flags
# --------------------------------------------------------------------------------------


def _normalize(term: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", term.lower().replace("_", " ").replace("-", " ")).strip()


def unknown_terms(business_terms: list[str], known_terms: set[str]) -> list[str]:
    """Return the business terms that match no documented metric name, label or synonym.

    A term counts as known when it contains, or is contained in, any known term after
    normalizing case and punctuation ("no-show rate" matches "no show rate").
    """
    known = {_normalize(t) for t in known_terms}
    unknown = []
    for term in business_terms:
        norm = _normalize(term)
        if not norm:
            continue
        if not any(norm in k or k in norm for k in known if k):
            unknown.append(term)
    return unknown


def review_reasons(
    *,
    retried: bool,
    tables: tuple[str, ...],
    result: pd.DataFrame | None,
    unknown_business_terms: list[str],
    table_threshold: int = config.REVIEW_TABLE_THRESHOLD,
) -> list[str]:
    """List every reason this answer should be checked by a person (empty = confident)."""
    reasons = []
    if retried:
        reasons.append("The first SQL attempt failed and was corrected automatically.")
    if unknown_business_terms:
        terms = ", ".join(f"'{t}'" for t in unknown_business_terms)
        reasons.append(f"The question uses {terms}, which has no documented definition.")
    if len(tables) > table_threshold:
        reasons.append(
            f"The query combines {len(tables)} tables (more than {table_threshold}), "
            "so joins are more likely to be wrong."
        )
    if result is not None and (result.empty or result.isna().all(axis=None)):
        # An aggregate over zero rows returns one row of NULLs, which is just as empty.
        reasons.append("The query returned no data.")
    return reasons
