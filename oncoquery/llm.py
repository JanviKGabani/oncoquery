"""Prompt building and Claude calls: question -> SQL draft, result -> plain-English answer.

Two calls per question:
1. `generate_sql` returns a structured SqlDraft (SQL, can-answer flag, business terms used).
   Structured outputs guarantee the JSON shape, so no fragile parsing.
2. `phrase_answer` turns the query result into a short answer that names the definition.

`use_semantic_layer` controls whether metric definitions go into the SQL prompt. It is the
only difference between the two arms of the ablation; schema, date rules and guardrails
are identical in both.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache

import anthropic
import pandas as pd
from pydantic import BaseModel, Field

from oncoquery import config
from oncoquery.semantic import Metric, SemanticLayer, metrics_prompt_text

logger = logging.getLogger(__name__)


class AssistantError(Exception):
    """The LLM call failed (API error, refusal or unusable output)."""


class SqlDraft(BaseModel):
    """What the model returns for a question."""

    can_answer: bool = Field(
        description="False if the tables cannot answer the question (data not available)."
    )
    decline_reason: str = Field(description="Why it cannot be answered; empty if it can.")
    sql: str = Field(description="One DuckDB SELECT query; empty string if can_answer is false.")
    business_terms: list[str] = Field(
        description=(
            "Business metric or definition terms used in the question, e.g. 'no-show rate', "
            "'wait time'. Not dates, clinic names or table names."
        )
    )
    assumptions: str = Field(description="Short note on any interpretation made; may be empty.")


@dataclass
class Usage:
    """Token counts accumulated across calls, for cost tracking."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    calls: int = 0

    def add(self, usage: anthropic.types.Usage) -> None:
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cache_read_tokens += usage.cache_read_input_tokens or 0
        self.calls += 1


@dataclass
class PromptContext:
    """Everything stable that goes into the SQL system prompt."""

    schema_text: str
    semantic: SemanticLayer | None
    allowed_tables: set[str] = field(default_factory=set)


@lru_cache(maxsize=4)
def get_client(api_key: str | None = None) -> anthropic.Anthropic:
    """Anthropic client. Without api_key, the SDK reads ANTHROPIC_API_KEY from the env."""
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def _date_rules() -> str:
    as_of = config.AS_OF_DATE
    today = as_of + timedelta(days=1)
    return (
        f"Data is complete through {as_of}. Treat today as {today}. So 'last month' means "
        f"{as_of:%B %Y}, 'this year' means {today.year}, 'last year' means {today.year - 1}, "
        "'last quarter' means the most recent complete calendar quarter, and 'last N months' "
        f"means the N complete months ending {as_of:%B %Y}. The data starts "
        f"{config.OPS_WINDOW_START}."
    )


def build_sql_system_prompt(ctx: PromptContext) -> str:
    """System prompt for SQL generation. Deterministic so it can be prompt-cached."""
    parts = [
        "You turn questions from cancer-center operations managers into one DuckDB SQL query.",
        "All data is synthetic.",
        "",
        "Rules:",
        "- Write exactly one SELECT query (WITH clauses are fine). Never modify data.",
        "- Use only the tables listed below, always schema-qualified (marts.<table>).",
        "- Return a small, readable result with clear column aliases. Round rates to 4 "
        "decimals as fractions (0.0593), minutes to 1 decimal.",
        f"- {_date_rules()}",
        "- If the tables cannot answer the question (the data does not exist, it asks for a "
        "prediction, or it needs information about something not recorded), set can_answer "
        "to false and explain in decline_reason. Do not guess with unrelated columns.",
        "- List in business_terms every metric or business concept the question relies on.",
        "",
        "## Tables",
        ctx.schema_text,
    ]
    if ctx.semantic is not None:
        parts += [
            "",
            "## Metric definitions (the semantic layer)",
            "Use these definitions exactly. Prefer the metric_* tables, and follow each "
            "metric's 'How to aggregate' rule when combining rows.",
            "",
            metrics_prompt_text(ctx.semantic),
        ]
    return "\n".join(parts)


def _user_message(question: str, previous_sql: str | None, previous_error: str | None) -> str:
    if previous_sql is None:
        return f"Question: {question}"
    return (
        f"Question: {question}\n\n"
        f"Your previous SQL failed.\nSQL:\n{previous_sql}\nError: {previous_error}\n"
        "Write a corrected query."
    )


def generate_sql(
    question: str,
    ctx: PromptContext,
    *,
    client: anthropic.Anthropic,
    usage: Usage,
    previous_sql: str | None = None,
    previous_error: str | None = None,
    model: str = config.MODEL,
) -> SqlDraft:
    """Ask the model for a SQL draft (or a decline) for one question.

    Raises:
        AssistantError: on API failure, refusal, or output that doesn't match the schema.
    """
    try:
        response = client.messages.parse(
            model=model,
            max_tokens=16000,
            output_config={"effort": config.EFFORT},
            system=[
                {
                    "type": "text",
                    "text": build_sql_system_prompt(ctx),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[
                {"role": "user", "content": _user_message(question, previous_sql, previous_error)}
            ],
            output_format=SqlDraft,
        )
    except anthropic.APIConnectionError as exc:
        raise AssistantError("Could not reach the Claude API. Check the connection.") from exc
    except anthropic.AuthenticationError as exc:
        raise AssistantError("The Claude API key is invalid.") from exc
    except TypeError as exc:
        # The SDK raises TypeError before sending when no credentials can be resolved.
        if "authentication" not in str(exc):
            raise
        raise AssistantError("No Claude API key found. Set ANTHROPIC_API_KEY.") from exc
    except anthropic.RateLimitError as exc:
        raise AssistantError("The Claude API is rate limited. Try again shortly.") from exc
    except anthropic.APIStatusError as exc:
        raise AssistantError(f"Claude API error ({exc.status_code}): {exc.message}") from exc

    usage.add(response.usage)
    if response.stop_reason == "refusal":
        raise AssistantError("The model declined to answer this question.")
    if response.parsed_output is None:
        raise AssistantError(f"The model returned no usable SQL (stop: {response.stop_reason}).")
    return response.parsed_output


ANSWER_SYSTEM = (
    "You explain query results to a cancer-center operations manager. Answer in one to "
    "three plain sentences. State the number(s) with units and the time period, and name "
    "the definition used in a short clause (for example 'counting check-in to chair "
    "start'). Use only numbers that appear in the result. Show rates as percentages with "
    "one decimal. If the result has many rows, summarize the most important ones. All data "
    "is synthetic; you don't need to say so."
)


def phrase_answer(
    question: str,
    sql: str,
    result: pd.DataFrame,
    definitions: list[Metric],
    *,
    client: anthropic.Anthropic,
    usage: Usage,
    model: str = config.MODEL,
) -> str:
    """Turn a query result into a short plain-English answer."""
    shown = result.head(50).to_csv(index=False)
    more = f"\n({len(result)} rows in total; first 50 shown.)" if len(result) > 50 else ""
    defs = "\n".join(f"- {m.label}: {m.definition}" for m in definitions) or "(none matched)"
    content = (
        f"Question: {question}\n\nSQL used:\n{sql}\n\nResult (CSV):\n{shown}{more}\n\n"
        f"Metric definitions involved:\n{defs}"
    )
    try:
        response = client.messages.create(
            model=model,
            max_tokens=2000,
            output_config={"effort": "low"},
            system=ANSWER_SYSTEM,
            messages=[{"role": "user", "content": content}],
        )
    except anthropic.APIError as exc:
        raise AssistantError(f"Could not phrase the answer: {exc}") from exc
    usage.add(response.usage)
    if response.stop_reason == "refusal":
        raise AssistantError("The model declined to phrase this answer.")
    return "".join(b.text for b in response.content if b.type == "text").strip()
