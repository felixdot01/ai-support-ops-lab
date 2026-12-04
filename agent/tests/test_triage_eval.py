import asyncio
import json

import pytest
from conftest import FakeTriager, triage_result

from hefstai_agent import triage_eval as te
from hefstai_agent.triage import PROMPT_SHA, TRIAGE_FIELDS, TriageOutcome

ROWS = [
    {"id": "a", "text": "t1", "expected": triage_result(team="billing", urgency="high").model_dump()},
    {"id": "b", "text": "t2", "expected": triage_result(team="technical", urgency="low").model_dump()},
    {"id": "c", "text": "t3", "expected": triage_result(team="account", urgency="medium").model_dump()},
    {"id": "d", "text": "t4", "expected": triage_result(team="billing", urgency="low").model_dump()},
]


def preds(**per_id):
    base = {r["id"]: dict(r["expected"]) for r in ROWS}
    for rid, changes in per_id.items():
        base[rid].update(changes)
    return base


def test_field_accuracy_and_exact_match():
    p = preds(b={"team": "billing"}, c={"urgency": "high", "team": "technical"})
    acc = te.field_accuracy(ROWS, p)
    assert acc["team"] == {"correct": 2, "total": 4, "accuracy": 0.5}
    assert acc["urgency"]["correct"] == 3
    assert acc["language"]["accuracy"] == 1.0
    assert acc["all_fields"]["correct"] == 2


def test_accuracy_only_counts_tickets_with_a_prediction():
    p = {k: v for k, v in preds().items() if k in ("a", "b")}
    acc = te.field_accuracy(ROWS, p)
    assert acc["team"]["total"] == 2 and acc["all_fields"]["accuracy"] == 1.0
    assert te.field_accuracy(ROWS, {})["team"]["accuracy"] == 0.0


def test_confusion_matrix_rows_are_expected_columns_predicted():
    p = preds(a={"team": "technical"}, d={"team": "account"})
    assert te.confusion(ROWS, p, "team") == {
        "account": {"account": 1}, "billing": {"account": 1, "technical": 1}, "technical": {"technical": 1},
    }


def test_percentile_and_cost():
    assert te.percentile([10, 20, 30, 40], 50) == 20
    assert te.percentile([10, 20, 30, 40], 95) == 40
    assert te.percentile([], 95) == 0.0
    assert te.cost_usd(1_000_000, 500_000, 1.0, 2.0) == pytest.approx(2.0)


def test_run_eval_scores_and_costs_without_the_api():
    triager = FakeTriager(triage_result())
    r = asyncio.run(te.run_eval(ROWS, triager, price_in=1.0, price_out=2.0))
    assert r["n_scored"] == 4 and r["n_errors"] == 0 and len(triager.calls) == 4
    assert r["tokens"] == {"input": 2000, "output": 240}
    assert r["cost_usd"] == pytest.approx((2000 * 1.0 + 240 * 2.0) / 1e6)
    assert set(r["predictions"]) == {"a", "b", "c", "d"}


def test_errors_are_counted_not_scored():
    r = asyncio.run(te.run_eval(ROWS, FakeTriager(error="api_connection"), 1.0, 2.0))
    assert r["n_scored"] == 0 and r["n_errors"] == 4 and r["errors"]["a"] == "api_connection"


def test_spend_cap_stops_the_run():
    triager = FakeTriager(triage_result())
    r = asyncio.run(te.run_eval(ROWS, triager, price_in=1000.0, price_out=1000.0, max_usd=0.01, concurrency=1))
    assert r["stopped_by_cap"] and len(triager.calls) < 4 and r["n_not_run"] > 0


def test_test_split_needs_confirmation_and_calls_nothing(capsys):
    assert te.main(["--split", "test", "--model", "m", "--price-in", "1", "--price-out", "1"]) == 2
    assert "--confirm-test" in capsys.readouterr().err


def test_main_writes_a_result_without_ticket_texts(tmp_path, monkeypatch, capsys):
    class Fake:
        def __init__(self, *a, **k):
            pass

        async def classify(self, text):
            return TriageOutcome(triage_result(), 500, 60, 100)

    monkeypatch.setattr(te, "Triager", Fake)
    code = te.main(["--split", "dev", "--model", "claude/odd model", "--price-in", "0.1", "--price-out", "0.5",
                    "--limit", "5", "--out", str(tmp_path)])
    assert code == 0
    files = list(tmp_path.glob("*.json"))
    assert [f.name for f in files] == ["triage-dev-claude-odd-model.json"]
    data = json.loads(files[0].read_text())
    assert data["prompt_sha"] == PROMPT_SHA and data["n_scored"] == 5 and data["split"] == "dev"
    for row in te.load_rows("dev")[:5]:
        assert row["text"] not in files[0].read_text()
    assert set(next(iter(data["predictions"].values()))) == set(TRIAGE_FIELDS)
    assert "all_fields" in capsys.readouterr().out
