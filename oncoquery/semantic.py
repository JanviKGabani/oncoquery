"""Load metric definitions (the semantic layer) for the assistant's prompt.

Definitions are written once, in dbt schema.yml files (`meta.metric` blocks plus model and
column descriptions). They can be read two ways:

- from one or more dbt schema.yml files directly, or
- from oncoquery/metrics.yaml, a flat export of those files (what the deployed app reads,
  so it doesn't need dbt installed).

`ONCOQUERY_SEMANTIC_PATH` (env var, comma-separated) chooses the source, so a different set
of definitions can be swapped in for comparison without code changes.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from oncoquery import config

logger = logging.getLogger(__name__)

DEFAULT_SCHEMA_PATH = config.ROOT / "dbt_project" / "models" / "marts" / "schema.yml"
METRICS_YAML_PATH = config.ROOT / "oncoquery" / "metrics.yaml"


@dataclass(frozen=True)
class Metric:
    """A documented business metric and the model that computes it."""

    name: str
    label: str
    model: str
    definition: str
    formula: str
    grain: str
    aggregate_rule: str
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True)
class Model:
    """A table the assistant may query, with its column descriptions."""

    name: str
    description: str
    columns: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SemanticLayer:
    """Everything the assistant knows about the meaning of the data."""

    models: tuple[Model, ...]
    metrics: tuple[Metric, ...]
    as_of_date: str = str(config.AS_OF_DATE)

    def known_terms(self) -> set[str]:
        """Lower-case metric names, labels and synonyms (used for 'unknown term' flags)."""
        terms: set[str] = set()
        for m in self.metrics:
            terms.add(m.name.replace("_", " "))
            terms.add(m.label.lower())
            terms.update(s.lower() for s in m.synonyms)
        return terms


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _parse_schema_yml(data: dict) -> tuple[list[Model], list[Metric]]:
    models, metrics = [], []
    for entry in data.get("models", []):
        columns = {c["name"]: _clean(c.get("description")) for c in entry.get("columns", [])}
        models.append(Model(entry["name"], _clean(entry.get("description")), columns))
        # dbt allows meta at the top level or under config; accept both.
        meta = entry.get("meta") or entry.get("config", {}).get("meta") or {}
        if "metric" in meta:
            m = meta["metric"]
            metrics.append(
                Metric(
                    name=m["name"],
                    label=m.get("label", m["name"]),
                    model=entry["name"],
                    definition=_clean(m.get("definition")),
                    formula=_clean(m.get("formula")),
                    grain=_clean(m.get("grain")),
                    aggregate_rule=_clean(m.get("aggregate_rule")),
                    synonyms=tuple(m.get("synonyms", [])),
                )
            )
    return models, metrics


def _parse_metrics_yaml(data: dict) -> tuple[list[Model], list[Metric]]:
    models = [Model(m["name"], m["description"], m.get("columns", {})) for m in data["models"]]
    metrics = [Metric(**{**m, "synonyms": tuple(m.get("synonyms", []))}) for m in data["metrics"]]
    return models, metrics


def load_semantic_layer(paths: list[Path] | None = None) -> SemanticLayer:
    """Load definitions from schema.yml and/or metrics.yaml files.

    Args:
        paths: files to read. Defaults to ONCOQUERY_SEMANTIC_PATH, else metrics.yaml.

    Returns:
        A SemanticLayer combining all files (later files win on duplicate model names).
    """
    if paths is None:
        env = os.getenv("ONCOQUERY_SEMANTIC_PATH")
        paths = [Path(p.strip()) for p in env.split(",")] if env else [METRICS_YAML_PATH]

    models: dict[str, Model] = {}
    metrics: dict[str, Metric] = {}
    as_of = str(config.AS_OF_DATE)
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"Semantic layer file not found: {path}")
        data = yaml.safe_load(path.read_text()) or {}
        if "metrics" in data and isinstance(data["metrics"], list) and "version" not in data:
            file_models, file_metrics = _parse_metrics_yaml(data)
            as_of = data.get("as_of_date", as_of)
        else:
            file_models, file_metrics = _parse_schema_yml(data)
        models.update({m.name: m for m in file_models})
        metrics.update({m.name: m for m in file_metrics})
        logger.info(
            "Loaded %d models, %d metrics from %s", len(file_models), len(file_metrics), path
        )
    return SemanticLayer(tuple(models.values()), tuple(metrics.values()), as_of)


def export_metrics_yaml(
    schema_paths: list[Path] | None = None, out_path: Path = METRICS_YAML_PATH
) -> Path:
    """Flatten dbt schema.yml definitions into metrics.yaml for the app."""
    layer = load_semantic_layer(schema_paths or [DEFAULT_SCHEMA_PATH])
    payload = {
        "generated_from": [
            str(p.relative_to(config.ROOT)) for p in (schema_paths or [DEFAULT_SCHEMA_PATH])
        ],
        "as_of_date": layer.as_of_date,
        "models": [
            {"name": m.name, "description": m.description, "columns": m.columns}
            for m in layer.models
        ],
        "metrics": [
            {
                "name": m.name,
                "label": m.label,
                "model": m.model,
                "definition": m.definition,
                "formula": m.formula,
                "grain": m.grain,
                "aggregate_rule": m.aggregate_rule,
                "synonyms": list(m.synonyms),
            }
            for m in layer.metrics
        ],
    }
    header = "# Generated by `python -m oncoquery.semantic`. Edit dbt schema.yml, not this file.\n"
    out_path.write_text(header + yaml.safe_dump(payload, sort_keys=False, width=100))
    return out_path


def metrics_prompt_text(layer: SemanticLayer) -> str:
    """Render metric definitions and table/column descriptions as prompt text."""
    lines = [f"Today's date for all relative dates is {layer.as_of_date}.", "", "## Metrics"]
    for m in layer.metrics:
        lines += [
            f"### {m.label} (`{m.name}`) - table marts.{m.model}",
            f"Definition: {m.definition}",
            f"Formula: {m.formula}",
            f"Grain: {m.grain}",
            f"How to aggregate: {m.aggregate_rule}",
        ]
        if m.synonyms:
            lines.append(f"Also called: {', '.join(m.synonyms)}")
        lines.append("")
    lines.append("## Table and column descriptions")
    for model in layer.models:
        lines.append(f"### marts.{model.name}: {model.description}")
        lines += [f"- {col}: {desc}" for col, desc in model.columns.items()]
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    out = export_metrics_yaml()
    logger.info("Wrote %s", out)
