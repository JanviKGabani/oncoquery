"""Tests for the semantic-layer loader."""

from pathlib import Path

import pytest

from oncoquery.semantic import (
    DEFAULT_SCHEMA_PATH,
    export_metrics_yaml,
    load_semantic_layer,
    metrics_prompt_text,
)

SCHEMA = """
version: 2
models:
  - name: metric_test
    description: A test metric table.
    config:
      meta:
        metric:
          name: test_rate
          label: Test rate
          definition: >
            Things that happened
            / things expected.
          formula: sum(a) / sum(b)
          grain: month
          aggregate_rule: Sum first.
          synonyms: [trial ratio]
    columns:
      - name: a
        description: Numerator.
  - name: dim_plain
    description: No metric here.
"""


def test_loads_schema_yml_with_config_meta(tmp_path: Path) -> None:
    path = tmp_path / "schema.yml"
    path.write_text(SCHEMA)
    layer = load_semantic_layer([path])
    assert [m.name for m in layer.models] == ["metric_test", "dim_plain"]
    (metric,) = layer.metrics
    assert metric.model == "metric_test"
    assert metric.definition == "Things that happened / things expected."
    assert "trial ratio" in layer.known_terms()


def test_export_round_trip_matches_schema(tmp_path: Path) -> None:
    out = export_metrics_yaml([DEFAULT_SCHEMA_PATH], tmp_path / "metrics.yaml")
    from_schema = load_semantic_layer([DEFAULT_SCHEMA_PATH])
    from_export = load_semantic_layer([out])
    assert from_export.metrics == from_schema.metrics
    assert from_export.models == from_schema.models


def test_env_var_swaps_definitions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "alt_schema.yml"
    path.write_text(SCHEMA)
    monkeypatch.setenv("ONCOQUERY_SEMANTIC_PATH", str(path))
    assert [m.name for m in load_semantic_layer().metrics] == ["test_rate"]


def test_committed_metrics_yaml_is_current() -> None:
    # metrics.yaml must be regenerated whenever schema.yml changes.
    assert load_semantic_layer().metrics == load_semantic_layer([DEFAULT_SCHEMA_PATH]).metrics


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_semantic_layer([tmp_path / "nope.yml"])


def test_prompt_text_contains_definitions() -> None:
    text = metrics_prompt_text(load_semantic_layer())
    assert "2026-11-30" in text
    assert "marts.metric_no_show_rate" in text
    assert "Never average" in text
