"""Rewrite the README's evaluation section from the saved run files in evals/results/.

Everything between the two marker comments is replaced, so the README never carries a
number that didn't come from a saved run.

Usage: python scripts/update_readme_results.py
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oncoquery import evals  # noqa: E402

log = logging.getLogger(__name__)
README = ROOT / "README.md"
START, END = "<!-- EVAL_RESULTS:START -->", "<!-- EVAL_RESULTS:END -->"


def update(readme: Path = README, results_dir: Path = evals.RESULTS_DIR) -> str:
    """Replace the marked block in the README; returns the new block."""
    text = readme.read_text()
    if START not in text or END not in text:
        raise ValueError(f"README is missing the {START} / {END} markers.")
    block = evals.results_markdown(results_dir)
    pattern = re.compile(re.escape(START) + ".*?" + re.escape(END), re.DOTALL)
    readme.write_text(pattern.sub(lambda _: f"{START}\n{block}\n{END}", text))
    return block


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    log.info(update())
