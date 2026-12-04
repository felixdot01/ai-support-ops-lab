import json
from collections import Counter
from pathlib import Path

import pytest

from hefstai_agent.policy import guess_language
from hefstai_agent.triage import TRIAGE_FIELDS, Triage

EVAL = Path(__file__).resolve().parents[1] / "eval"
SPLITS = {"dev": 150, "test": 100}
TEAM_OF_CATEGORY = {
    "billing_payment": "billing", "refund": "billing", "plans_pricing": "billing",
    "account_access": "account", "privacy_data": "account",
    "bug_error": "technical", "how_to": "technical", "integrations_api": "technical", "other": "technical",
}


def load(split):
    return [json.loads(line) for line in (EVAL / f"triage_{split}.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("split,size", SPLITS.items())
def test_size_and_fields(split, size):
    rows = load(split)
    assert len(rows) == size
    for r in rows:
        assert set(r) == {"id", "lang", "text", "expected", "reviewed"}
        assert set(r["expected"]) == set(TRIAGE_FIELDS)
        Triage(**r["expected"])  # every label is a valid enum value
        assert r["lang"] == r["expected"]["language"]
        assert isinstance(r["reviewed"], bool) and r["text"].strip()


@pytest.mark.parametrize("split", SPLITS)
def test_ids_are_unique_and_prefixed(split):
    ids = [r["id"] for r in load(split)]
    assert len(set(ids)) == len(ids) and all(i.startswith(f"triage-{split}-") for i in ids)


def test_no_text_is_repeated_within_or_across_splits():
    texts = [r["text"].strip().lower() for split in SPLITS for r in load(split)]
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize("split", SPLITS)
def test_labels_are_consistent_with_the_team_mapping(split):
    for r in load(split):
        e = r["expected"]
        assert TEAM_OF_CATEGORY[e["category"]] == e["team"], r["id"]


@pytest.mark.parametrize("split", SPLITS)
def test_dataset_is_reasonably_balanced(split):
    rows = load(split)
    teams = Counter(r["expected"]["team"] for r in rows)
    assert set(teams) == {"billing", "technical", "account"}
    assert all(0.25 <= n / len(rows) <= 0.42 for n in teams.values()), teams
    langs = Counter(r["lang"] for r in rows)
    assert all(0.30 <= n / len(rows) <= 0.70 for n in langs.values()), langs
    for field in ("urgency", "sentiment", "intent"):
        assert len({r["expected"][field] for r in rows}) >= 3, field
    assert sum(r["expected"]["urgency"] == "high" for r in rows) >= 0.10 * len(rows)


@pytest.mark.parametrize("split", SPLITS)
def test_language_labels_match_a_simple_heuristic(split):
    rows = load(split)
    agree = sum(guess_language(r["text"]) == r["lang"] for r in rows)
    assert agree / len(rows) >= 0.97


def test_no_secrets_or_personal_data_in_texts():
    import re
    pattern = re.compile(r"@[\w.-]+\.\w+|\b\d{3}[.\s-]?\d{3}[.\s-]?\d{3}[.\s-]?\d{2}\b|sk-[A-Za-z0-9]{10,}")
    for split in SPLITS:
        for r in load(split):
            assert not pattern.search(r["text"]), r["id"]
