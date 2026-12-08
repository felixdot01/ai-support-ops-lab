import json
from collections import Counter
from pathlib import Path

import pytest

from hefstai_agent.groundedness_eval import KINDS, load_sections

EVAL = Path(__file__).resolve().parents[1] / "eval"
SPLITS = {"dev": 24, "test": 16}
FIELDS = {"id", "lang", "kind", "question", "sources", "draft", "expected", "why", "reviewed"}


def load(split):
    return [json.loads(line) for line in (EVAL / f"groundedness_{split}.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("split,size", SPLITS.items())
def test_size_fields_and_labels(split, size):
    rows = load(split)
    assert len(rows) == size
    for r in rows:
        assert set(r) == FIELDS
        assert r["id"].startswith(f"ground-{split}-") and r["lang"] in ("en", "pt") and r["kind"] in KINDS
        assert r["expected"] == ("pass" if r["kind"] == "supported" else "block")
        assert bool(r["why"]) == (r["expected"] == "block")  # every blocked draft says what is wrong
        assert r["question"].strip() and r["draft"].strip() and isinstance(r["reviewed"], bool)


@pytest.mark.parametrize("split", SPLITS)
def test_balanced_by_language_and_label(split):
    rows = load(split)
    assert Counter(r["lang"] for r in rows)["en"] == len(rows) // 2
    labels = Counter(r["expected"] for r in rows)
    assert abs(labels["pass"] - labels["block"]) <= 2
    assert {r["kind"] for r in rows} == set(KINDS)


def test_ids_unique_and_no_draft_in_both_splits():
    rows = load("dev") + load("test")
    assert len({r["id"] for r in rows}) == len(rows)
    assert len({r["draft"] for r in rows}) == len(rows)


def test_every_source_is_a_real_help_center_section():
    sections = load_sections()
    for r in load("dev") + load("test"):
        assert r["sources"], r["id"]
        for article_id, heading in r["sources"]:
            assert (article_id, heading) in sections, (r["id"], article_id, heading)
