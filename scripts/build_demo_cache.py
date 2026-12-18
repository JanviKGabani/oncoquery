"""Answer the app's example questions once (real API calls) and save them for demo mode.

The deployed app serves these saved answers without spending API credits. Needs
ANTHROPIC_API_KEY. Costs one assistant call per example question (6 by default).

Usage: python scripts/build_demo_cache.py
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from app.common import DEMO_ANSWERS_PATH, EXAMPLE_QUESTIONS, answer_to_dict  # noqa: E402
from oncoquery import config  # noqa: E402
from oncoquery.assistant import Assistant  # noqa: E402

log = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(ROOT / ".env")
    assistant = Assistant(use_semantic_layer=True)
    answers = []
    for question in EXAMPLE_QUESTIONS:
        ans = assistant.ask(question)
        log.info("%-14s %s", ans.status, question)
        if ans.status == "error":  # don't save outages or missing-key errors as answers
            raise SystemExit(f"Stopped: {question!r} failed: {ans.review_reasons}")
        answers.append(answer_to_dict(ans, config.MODEL))
    payload = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": config.MODEL,
        "answers": answers,
    }
    DEMO_ANSWERS_PATH.write_text(json.dumps(payload, indent=2))
    log.info("Wrote %d answers to %s", len(answers), DEMO_ANSWERS_PATH)


if __name__ == "__main__":
    main()
