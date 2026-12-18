"""Pipeline tests with a fake Claude client (no network, real read-only DuckDB)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from oncoquery.assistant import Assistant
from oncoquery.llm import SqlDraft

GOOD_SQL = (
    "select round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate "
    "from marts.metric_no_show_rate"
)


def _usage() -> SimpleNamespace:
    return SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0)


class FakeMessages:
    """Returns queued SqlDrafts from parse() and a fixed sentence from create()."""

    def __init__(self, drafts: list[SqlDraft]) -> None:
        self.drafts = list(drafts)
        self.parse_calls: list[dict] = []

    def parse(self, **kwargs: object) -> SimpleNamespace:
        self.parse_calls.append(kwargs)
        return SimpleNamespace(
            parsed_output=self.drafts.pop(0), usage=_usage(), stop_reason="end_turn"
        )

    def create(self, **kwargs: object) -> SimpleNamespace:
        text = SimpleNamespace(type="text", text="The no-show rate was 5.9%.")
        return SimpleNamespace(content=[text], usage=_usage(), stop_reason="end_turn")


def draft(sql: str = GOOD_SQL, terms: list[str] | None = None, can: bool = True) -> SqlDraft:
    return SqlDraft(
        can_answer=can,
        decline_reason="" if can else "Patient satisfaction is not recorded.",
        sql=sql if can else "",
        business_terms=terms if terms is not None else ["no-show rate"],
        assumptions="",
    )


def make(drafts: list[SqlDraft], semantic: bool = True) -> tuple[Assistant, FakeMessages]:
    messages = FakeMessages(drafts)
    client = SimpleNamespace(messages=messages)
    return Assistant(use_semantic_layer=semantic, client=client), messages  # type: ignore[arg-type]


def test_confident_answer() -> None:
    assistant, _ = make([draft()])
    ans = assistant.ask("What is the overall no-show rate?")
    assert ans.status == "answered"
    assert ans.result is not None and len(ans.result) == 1
    assert ans.sql.endswith("LIMIT 1000")
    assert [m.name for m in ans.definitions] == ["no_show_rate"]
    assert ans.usage.calls == 2


def test_one_retry_then_flag() -> None:
    assistant, messages = make([draft("select * from raw.patients"), draft()])
    ans = assistant.ask("What is the overall no-show rate?")
    assert ans.attempts == 2
    assert ans.status == "needs_review"
    assert any("corrected automatically" in r for r in ans.review_reasons)
    # The second prompt must carry the first error back to the model.
    assert "not allowed" in messages.parse_calls[1]["messages"][0]["content"]


def test_two_failures_is_an_error() -> None:
    assistant, _ = make([draft("select nope from marts.dim_clinics")] * 2)
    ans = assistant.ask("Something")
    assert ans.status == "error"
    assert ans.attempts == 2
    assert "failed twice" in ans.review_reasons[0]


def test_decline() -> None:
    assistant, _ = make([draft(can=False)])
    ans = assistant.ask("What is patient satisfaction?")
    assert ans.status == "declined"
    assert "not recorded" in ans.answer


def test_unknown_term_is_flagged() -> None:
    assistant, _ = make([draft(terms=["readmission rate"])])
    ans = assistant.ask("What is the readmission rate?")
    assert ans.status == "needs_review"
    assert any("readmission rate" in r for r in ans.review_reasons)


def test_empty_result_is_flagged() -> None:
    sql = "select * from marts.dim_clinics where clinic_id = 'CL99'"
    assistant, _ = make([draft(sql, terms=[])])
    ans = assistant.ask("Show clinic CL99")
    assert ans.status == "needs_review"
    assert any("no data" in r for r in ans.review_reasons)


@pytest.mark.parametrize("semantic", [True, False])
def test_ablation_switch_changes_only_prompt(semantic: bool) -> None:
    assistant, messages = make([draft()], semantic=semantic)
    assistant.ask("What is the overall no-show rate?")
    system = messages.parse_calls[0]["system"][0]["text"]
    assert ("Metric definitions" in system) is semantic
    assert "marts.fct_infusion_visits(" in system


def test_all_null_result_is_flagged() -> None:
    sql = (
        "select avg(wait_minutes) as avg_wait from marts.fct_infusion_visits "
        "where year(appointment_date) = 2023"
    )
    assistant, _ = make([draft(sql, terms=["wait time"])])
    ans = assistant.ask("Average wait in 2023?")
    assert ans.status == "needs_review"
