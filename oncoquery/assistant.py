"""The question-answering pipeline used by the app and the eval harness.

question -> SQL draft -> guardrails -> read-only query -> answer, with one self-correction
retry and human-review flags. Kept separate from llm.py so the flow can be tested with a
fake client and no network.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import anthropic
import pandas as pd

from oncoquery import config, db
from oncoquery.guardrails import GuardrailError, review_reasons, unknown_terms, validate_sql
from oncoquery.llm import (
    AssistantError,
    PromptContext,
    Usage,
    generate_sql,
    get_client,
    phrase_answer,
)
from oncoquery.semantic import Metric, SemanticLayer, load_semantic_layer

logger = logging.getLogger(__name__)


@dataclass
class Answer:
    """Everything the UI and the evals need about one question."""

    question: str
    status: str  # "answered" | "needs_review" | "declined" | "error"
    answer: str = ""
    sql: str = ""
    result: pd.DataFrame | None = None
    tables: tuple[str, ...] = ()
    definitions: list[Metric] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    business_terms: list[str] = field(default_factory=list)
    assumptions: str = ""
    attempts: int = 0
    errors: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0.0

    @property
    def needs_review(self) -> bool:
        return self.status in ("needs_review", "error")


def _definitions_used(
    semantic: SemanticLayer, tables: tuple[str, ...], terms: list[str]
) -> list[Metric]:
    """Metrics whose table was queried, or whose name/synonym matches a question term."""
    used = []
    term_text = " ".join(terms).lower()
    for metric in semantic.metrics:
        names = {metric.name.replace("_", " "), metric.label.lower(), *metric.synonyms}
        if f"marts.{metric.model}" in tables or any(n.lower() in term_text for n in names):
            used.append(metric)
    return used


class Assistant:
    """Answers questions against the marts schema.

    Args:
        use_semantic_layer: include metric definitions in the SQL prompt (ablation switch).
        client: Anthropic client; defaults to one built from the environment.
        semantic: definitions to use; defaults to load_semantic_layer().
        phrase: call the model a second time to phrase the answer (evals can skip it).
    """

    def __init__(
        self,
        use_semantic_layer: bool = True,
        client: anthropic.Anthropic | None = None,
        semantic: SemanticLayer | None = None,
        phrase: bool = True,
        model: str = config.MODEL,
    ) -> None:
        self.client = client or get_client()
        self.semantic = semantic or load_semantic_layer()
        self.use_semantic_layer = use_semantic_layer
        self.phrase = phrase
        self.model = model
        tables = db.describe_schema()
        self.ctx = PromptContext(
            schema_text=db.schema_prompt_text(tables),
            semantic=self.semantic if use_semantic_layer else None,
            allowed_tables=set(tables),
        )

    def ask(self, question: str) -> Answer:
        """Answer one question. Never raises for expected failures; see Answer.status."""
        start = time.perf_counter()
        ans = Answer(question=question, status="error")
        try:
            self._run(ans)
        except AssistantError as exc:
            ans.status = "error"
            ans.errors.append(str(exc))
            ans.review_reasons.append(str(exc))
        ans.seconds = round(time.perf_counter() - start, 2)
        return ans

    def _run(self, ans: Answer) -> None:
        previous_sql: str | None = None
        previous_error: str | None = None

        # At most two attempts: the first, plus ONE self-correction with the error message.
        for attempt in (1, 2):
            ans.attempts = attempt
            draft = generate_sql(
                ans.question,
                self.ctx,
                client=self.client,
                usage=ans.usage,
                previous_sql=previous_sql,
                previous_error=previous_error,
                model=self.model,
            )
            ans.business_terms = draft.business_terms
            ans.assumptions = draft.assumptions
            if not draft.can_answer:
                ans.status = "declined"
                ans.answer = (
                    draft.decline_reason or "This question can't be answered from the data."
                )
                ans.review_reasons = [ans.answer]
                return
            ans.sql = draft.sql
            try:
                checked = validate_sql(draft.sql, self.ctx.allowed_tables, db.sql_dialect())
                result = db.run_query(checked.sql)
            except (GuardrailError, db.QueryError) as exc:
                ans.errors.append(str(exc))
                previous_sql, previous_error = draft.sql, str(exc)
                logger.info("Attempt %d failed: %s", attempt, exc)
                continue
            ans.sql, ans.tables, ans.result = checked.sql, checked.tables, result
            break
        else:
            ans.status = "error"
            ans.answer = "I couldn't build a working query for this question."
            ans.review_reasons = [
                f"The SQL failed twice. Last error: {ans.errors[-1]}",
            ]
            return

        ans.definitions = _definitions_used(self.semantic, ans.tables, ans.business_terms)
        ans.review_reasons = review_reasons(
            retried=ans.attempts > 1,
            tables=ans.tables,
            result=ans.result,
            unknown_business_terms=unknown_terms(ans.business_terms, self.semantic.known_terms()),
        )
        ans.status = "needs_review" if ans.review_reasons else "answered"
        has_data = ans.result is not None and not ans.result.isna().all(axis=None)
        if self.phrase and has_data and not ans.result.empty:
            ans.answer = phrase_answer(
                ans.question,
                ans.sql,
                ans.result,
                ans.definitions,
                client=self.client,
                usage=ans.usage,
                model=self.model,
            )
        elif not has_data or ans.result.empty:
            ans.answer = "The query ran but returned no data."


def main() -> None:
    """Command line: python -m oncoquery.assistant "question" [--no-semantic]."""
    import argparse

    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(description="Ask OncoQuery a question.")
    parser.add_argument("question")
    parser.add_argument("--no-semantic", action="store_true", help="omit metric definitions")
    args = parser.parse_args()

    ans = Assistant(use_semantic_layer=not args.no_semantic).ask(args.question)
    print(f"Status: {ans.status}")
    print(f"Answer: {ans.answer}")
    if ans.review_reasons:
        print("Review:", *ans.review_reasons, sep="\n  - ")
    if ans.sql:
        print(f"SQL:\n{ans.sql}")
    if ans.result is not None:
        print(ans.result.head(20).to_string(index=False))
    print(f"Tokens in/out: {ans.usage.input_tokens}/{ans.usage.output_tokens}, {ans.seconds}s")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()
