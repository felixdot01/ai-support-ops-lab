"""The Lab 8 answer judge, with a fake Claude client (free)."""
import asyncio
from types import SimpleNamespace

import pytest

from hefstai_agent import qa_judge
from hefstai_agent.qa_judge import Judge, Judgement

GOOD = Judgement(correct=True, complete=True, grounded=True, language_ok=True, verdict="pass", reason="ok")
BAD = Judgement(correct=False, complete=True, grounded=False, language_ok=True, unsupported_claims=["30-day trial"],
                verdict="fail", reason="invents a trial")


class FakeMessages:
    def __init__(self, outputs):
        self.outputs, self.calls = list(outputs), []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        parsed, stop = out
        return SimpleNamespace(parsed_output=parsed, stop_reason=stop,
                               usage=SimpleNamespace(input_tokens=2000, output_tokens=100))


def judge(*outputs):
    m = FakeMessages(outputs)
    return Judge("claude-sonnet-5-5", client=SimpleNamespace(messages=m)), m


def test_judge_sends_articles_question_and_reply_as_data():
    j, m = judge((GOOD, "end_turn"))
    o = asyncio.run(j.grade("How much is Pro?", "EUR 19.", qa_judge.articles_text(["plans-and-pricing"])))
    assert o.result == GOOD and o.error is None
    call = m.calls[0]
    assert call["system"] == qa_judge.JUDGE_PROMPT and call["output_format"] is Judgement
    content = call["messages"][0]["content"]
    assert '<article id="plans-and-pricing"' in content and "EUR 19" in content and "<reply>" in content


@pytest.mark.parametrize("output,error", [((GOOD, "max_tokens"), "stop_max_tokens"), ((None, "refusal"), "stop_refusal")])
def test_a_cut_or_refused_answer_is_an_error_not_a_grade(output, error):
    j, _ = judge(output)
    assert asyncio.run(j.grade("q", "r", "")).error == error


def test_articles_text_skips_unknown_ids():
    text = qa_judge.articles_text(["refund-policy", "no-such-article"])
    assert text.count("<article ") == 1 and "14 days" in text


def _run_rows():
    rows = []
    for n, lang in enumerate(["en", "pt"] * 30, 1):
        tid = f"qa-test-{n:03d}"
        kind = "reply" if n <= 40 else "draft"
        rows.append({"run": "baseline", "id": tid, "lang": lang, "cited": ["plans-and-pricing"],
                     "reply": f"Answer {n}\n\nSource: Plans and pricing" if kind == "reply" else "",
                     "draft": f"Draft {n}" if kind == "draft" else ""})
    return rows


def test_sheet_is_balanced_deterministic_and_split():
    cases = {f"qa-test-{n:03d}": {"text": f"Question {n}", "articles": ["plans-and-pricing"]} for n in range(1, 61)}
    items = qa_judge.sheet_items(_run_rows(), cases, n=40)
    assert len(items) == 40 and items == qa_judge.sheet_items(_run_rows(), cases, n=40)
    assert sum(i["lang"] == "pt" for i in items) == 20
    assert sum(i["split"] == "dev" for i in items) == 20
    assert all("Source:" not in i["answer"] for i in items)
    assert len({i["ticket"] for i in items}) == 40
    for lang in ("en", "pt"):
        assert sum(i["split"] == "dev" for i in items if i["lang"] == lang) == 10


def test_sheet_adds_other_versions_of_a_ticket_in_the_same_split():
    rows = _run_rows()[:20]
    rows += [dict(r, run="haiku-check", reply=r["reply"].replace("Answer", "Other answer") if r["id"] != "qa-test-001" else r["reply"])
             for r in rows]
    cases = {r["id"]: {"text": "q", "articles": []} for r in rows}
    items = qa_judge.sheet_items(rows, cases, n=40)
    assert len(items) == 39  # qa-test-001 has the same text in both runs, so it counts once
    split = {}
    for i in items:
        assert split.setdefault(i["ticket"], i["split"]) == i["split"]


def test_sheet_tops_up_with_stopped_drafts():
    rows = _run_rows()
    for r in rows[30:40]:
        r["reply"] = ""  # only 30 answers were sent
    for r in rows[30:]:
        r["draft"] = "Draft"
    cases = {r["id"]: {"text": "q", "articles": []} for r in rows}
    items = qa_judge.sheet_items(rows, cases, n=40)
    assert sum(i["kind"] == "sent" for i in items) == 30 and sum(i["kind"] == "stopped_draft" for i in items) == 10


def test_sheet_roundtrip_and_validation(tmp_path):
    path = tmp_path / "grades.csv"
    items = [{"item": "g01", "split": "dev", "run": "b", "ticket": "t", "lang": "pt", "kind": "sent",
              "question": "Quanto custa?", "answer": "EUR 19, \"por mês\"", "cited": "plans-and-pricing",
              "maintainer_verdict": " Pass ", "maintainer_note": ""}]
    qa_judge.write_sheet(items, path)
    assert qa_judge.read_sheet(path)[0]["maintainer_verdict"] == "pass"
    qa_judge.write_sheet([{**items[0], "maintainer_verdict": "maybe"}], path)
    with pytest.raises(SystemExit):
        qa_judge.read_sheet(path)


def test_agreement_counts_errors_as_disagreement():
    rows = [{"maintainer_verdict": m, "judge_verdict": j} for m, j in
            [("pass", "pass")] * 17 + [("fail", "fail")] * 1 + [("fail", "pass"), ("pass", "error"), ("", "pass")]]
    a = qa_judge.agreement(rows)
    assert a["items"] == 20 and a["agree"] == 18 and a["agreement"] == 0.9 and a["meets_target"]
    assert a["confusion"]["maintainer_fail_judge_pass"] == 1 and a["confusion"]["maintainer_pass_judge_error"] == 1


def test_judged_kpis():
    rows = [{"lang": "en", "judge": GOOD.model_dump()}, {"lang": "pt", "judge": BAD.model_dump()},
            {"lang": "pt", "judge": None}]
    k = qa_judge.judged_kpis(rows)
    assert k["answers_judged"] == 2 and k["judge_errors"] == 1
    assert k["groundedness"] == 0.5 and k["hallucination_rate"] == 0.5 and k["pt_en_gap_points"] == 100.0


def test_budget_stops_judging(monkeypatch):
    j, m = judge((GOOD, "end_turn"))
    items = [{"item": "g01", "lang": "en", "question": "q", "answer": "a", "cited": "plans-and-pricing",
              "maintainer_verdict": "pass"}] * 2
    out = asyncio.run(qa_judge.judge_items(items, j, 2.0, 10.0, max_usd=0.001))
    assert [r["judge_verdict"] for r in out] == ["pass", "error"] and len(m.calls) == 1
