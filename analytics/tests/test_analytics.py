"""Lab 9 analytics: metrics, synthetic load, Voice of Customer and cost reports. No network, no model calls."""
import re
import sqlite3
from pathlib import Path

import pytest

from hefstai_agent.events import EventStore
from hefstai_analytics import cost, synthetic, voc
from hefstai_analytics.metrics import compute, conversations, load, percentile

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def synthetic_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("syn") / "events.sqlite3"
    synthetic.generate(path)
    return path


def store_with(tmp_path, rows):
    store = EventStore(tmp_path / "e.sqlite3")
    for r in rows:
        assert store.record(r)
    return tmp_path / "e.sqlite3"


def msg(cid, ts, action="answer", reason="answered", **kw):
    return {"kind": "message", "conversation_id": cid, "ts": ts, "action": action, "reason": reason,
            "handed_off": action == "escalate", **kw}


def test_metrics_on_a_small_hand_made_set(tmp_path):
    path = store_with(tmp_path, [
        msg(1, "2026-12-01T09:00:00Z", category="how_to", language="en", sentiment="neutral", ms=4000, cost_usd=0.004,
            cited=["getting-started"]),
        msg(1, "2026-12-01T09:05:00Z", category="how_to", ms=5000, cost_usd=0.004, cited=["getting-started"]),
        msg(2, "2026-12-01T10:00:00Z", "escalate", "low_confidence", category="bug_error", language="pt",
            sentiment="negative", ms=900, cost_usd=0.001, plan="pro"),
        {"kind": "sla_warning", "conversation_id": 2, "ts": "2026-12-01T16:00:00Z", "plan": "pro"},
        {"kind": "sla_breach", "conversation_id": 2, "ts": "2026-12-02T09:00:00Z", "plan": "pro"},
        msg(3, "2026-12-02T11:00:00Z", "escalate", "refund_request", category="refund", language="en", ms=700,
            cost_usd=0.0002),
        msg(4, "2026-12-02T12:00:00Z", category="plans_pricing", language="en", ms=6000, cost_usd=0.004,
            sla_risk=True, handed_off=True),
    ])
    rows, source = load(path)
    m = compute(rows)
    assert source == "production"
    assert m["conversations"] == 4 and m["messages"] == 5 and m["period"]["days"] == 2
    assert m["ai_resolved"] == 1 and m["ai_resolution_rate"] == 0.25  # conversation 4 went to people (SLA risk)
    assert m["handed_off"] == 3 and m["handoff_reasons"] == {"low_confidence": 1, "refund_request": 1}
    assert m["knowledge_gaps"] == {"bug_error": 1} and m["negative_by_category"] == {"bug_error": 1}
    assert m["sla"]["breaches"] == 1 and m["sla"]["warnings"] == 1 and m["sla"]["compliance"] == 0.6667
    assert m["sla"]["by_plan"]["pro"] == {"handed_off": 1, "warnings": 1, "breaches": 1, "compliance": 0.0}
    assert m["sla"]["by_plan"]["unknown"]["handed_off"] == 2
    assert m["bot_first_response_ms"] == {"p50": 900, "p95": 6000}  # first message of each conversation
    assert m["cost_usd"] == 0.0132 and m["top_articles"] == {"getting-started": 2}
    assert m["by_language"]["pt"] == {"conversations": 1, "ai_resolution": 0.0}
    assert m["csat_estimate"] == 0.75  # 1 resolved + 2 handed off without breach, the breached one is negative
    assert m["daily_conversations"] == {"2026-12-01": 2, "2026-12-02": 2}


def test_alert_without_messages_is_not_a_conversation(tmp_path):
    path = store_with(tmp_path, [{"kind": "sla_warning", "conversation_id": 9}])
    assert conversations(load(path)[0]) == {} and compute(load(path)[0])["conversations"] == 0


def test_percentile_is_nearest_rank():
    assert percentile([], 95) is None
    assert percentile(list(range(1, 101)), 95) == 95 and percentile([3, 1, 2], 50) == 2


def test_synthetic_load_meets_the_v2_size_and_is_reproducible(synthetic_db, tmp_path):
    rows, source = load(synthetic_db)
    m = compute(rows)
    assert source == "synthetic (seed 9, 150 conversations)"
    assert m["conversations"] >= 100 and m["period"]["days"] == 14
    assert m["sla"]["warnings"] > 0 and m["sla"]["breaches"] > 0  # the alerts show up on the dashboard
    assert set(m["by_language"]) == {"en", "pt"}
    again = tmp_path / "again.sqlite3"
    synthetic.generate(again)
    assert compute(load(again)[0]) == m
    with pytest.raises(FileExistsError):
        synthetic.generate(again)


def test_synthetic_sla_events_follow_the_checker_rules(synthetic_db):
    db = sqlite3.connect(synthetic_db)
    breaches = db.execute("SELECT conversation_id FROM events WHERE kind = 'sla_breach'").fetchall()
    for (cid,) in breaches:  # a breach always comes after a warning, and only for a handed-off conversation
        kinds = [k for (k,) in db.execute("SELECT kind FROM events WHERE conversation_id = ? ORDER BY ts", (cid,))]
        assert "sla_warning" in kinds and kinds.index("sla_warning") < kinds.index("sla_breach")
        assert db.execute("SELECT max(handed_off) FROM events WHERE conversation_id = ?", (cid,)).fetchone()[0] == 1


def test_voc_report_cites_the_dashboard_numbers(synthetic_db):
    rows, source = load(synthetic_db)
    m = compute(rows)
    text = voc.render(m, source)
    assert "Synthetic" in text or "synthetic" in text
    assert f"{100 * m['ai_resolution_rate']:.1f}%" in text and f"{100 * m['sla']['compliance']:.1f}%" in text
    top = next(iter(m["contact_reasons"]))
    assert f"| {voc.name(top)} | {m['contact_reasons'][top]} |" in text
    assert "proxy" in text and "survey" in text


def test_committed_reports_match_the_synthetic_data(synthetic_db):
    """The reports in docs/ are the output of the generators on the seeded synthetic load."""
    rows, source = load(synthetic_db)
    m = compute(rows)
    assert (ROOT / "docs/lab-09-voc-report.md").read_text() == voc.render(m, source)
    assert (ROOT / "docs/lab-09-cost-report.md").read_text() == cost.render(cost.report(m, source))


def test_cost_report_against_the_ceiling(synthetic_db):
    rows, source = load(synthetic_db)
    r = cost.report(compute(rows), source, usd_eur=0.9, console_usd=1.25)
    assert r["fixed_eur"] == 12.0 and r["within_ceiling"] is True
    assert r["total_month_eur"] == pytest.approx(12.0 + r["api_usd"] / 14 * 30 * 0.9, abs=0.01)
    assert r["conversations_per_month_at_ceiling"] > 500
    text = cost.render(r)
    assert "within the EUR 15 ceiling" in text and "USD 1.25" in text and "1.4561" in text


def test_cost_report_flags_a_total_above_the_ceiling():
    m = {"period": {"days": 1}, "cost_usd": 1.0, "conversations": 200, "messages": 240, "cost_per_conversation_usd": 0.005}
    r = cost.report(m, "test", usd_eur=1.0)
    assert not r["within_ceiling"] and "ABOVE" in cost.render(r)


def test_no_module_reads_or_prints_free_text():
    """The analytics only know the events table's enum and number columns."""
    for path in (ROOT / "analytics/hefstai_analytics").glob("*.py"):
        assert not re.search(r"content|message_text|reply_text|note_text", path.read_text()), path.name


def test_clis(synthetic_db, capsys):
    assert voc.main([str(synthetic_db)]) == 0 and "# Voice of Customer report" in capsys.readouterr().out
    assert voc.main([]) == 2
    assert cost.main([str(synthetic_db), "--usd-eur", "0.86"]) == 0 and "EUR 15" in capsys.readouterr().out


def test_dashboard_renders_without_errors(synthetic_db):
    """Runs the Streamlit script headless (streamlit's own test runner, no browser, no server)."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(ROOT / "analytics/hefstai_analytics/dashboard.py"), default_timeout=30)
    app.run()  # no file given: a clear error message, no exception
    assert not app.exception and app.error
    import sys
    argv = sys.argv
    try:
        sys.argv = ["dashboard.py", str(synthetic_db)]
        app = AppTest.from_file(str(ROOT / "analytics/hefstai_analytics/dashboard.py"), default_timeout=30)
        app.run()
    finally:
        sys.argv = argv
    assert not app.exception
    assert "Synthetic data" in app.warning[0].value
    labels = [m.label for m in app.metric]
    assert labels[:3] == ["AI resolution", "Handed off", "SLA compliance"]
    m = compute(load(synthetic_db)[0])
    assert app.metric[0].value == f"{100 * m['ai_resolution_rate']:.1f}%"


def test_production_scenarios_break_down_each_item(synthetic_db):
    m = compute(load(synthetic_db)[0])
    small, medium, large = cost.production(m, usd_eur=1.0)
    assert [s["per_day"] for s in (small, medium, large)] == [10, 100, 1000]
    for s in (small, medium, large):
        assert s["total_eur"] == pytest.approx(sum(s["items"].values()), abs=0.05)
    assert small["items"]["Langfuse Cloud traces"] == 0 and large["items"]["Langfuse Cloud traces"] >= 29
    assert large["items"]["Fact check, Sonnet 5.5"] > large["items"]["Answer, Haiku 5.5"]
    assert not small["daily_cap_hit"] and large["daily_cap_hit"] and large["console_limit_hit"]
    assert cost.langfuse_usd(50_000) == 0 and cost.langfuse_usd(100_000) == 29 and cost.langfuse_usd(250_000) == 29 + 12


def test_public_demo_entry_point_uses_only_synthetic_data():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(ROOT / "analytics/streamlit_app.py"), default_timeout=60)
    app.run()
    assert not app.exception
    assert app.warning[0].value.startswith("Synthetic data: synthetic (seed 9, 150 conversations)")
    assert len(app.metric) == 6
