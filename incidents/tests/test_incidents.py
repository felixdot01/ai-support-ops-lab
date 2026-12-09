"""The five Lab 7 incidents, run against the simulator over real loopback HTTP. Free; about 15 seconds.

    python -m pytest -q -p no:cacheprovider incidents/tests

Each test is one incident: the fault, the symptom a person would see, and the signal that diagnoses it.
"""
import shutil
import socket
import threading
import time
from pathlib import Path

import httpx2
import pytest
import uvicorn

from incidents.sim import ROOT, build

QUESTION = "How much does the Pro plan cost?"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    kb = tmp_path_factory.mktemp("kb")
    for p in (ROOT / "kb" / "articles").glob("*.md"):
        shutil.copy(p, kb / p.name)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    app, state = build(base, kb_dir=Path(kb), model_timeout=1.0)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    http = httpx2.Client(base_url=base, timeout=30.0, trust_env=False)  # loopback only, never a proxy

    def send(text=QUESTION, fault=None):
        http.post("/lab/reset")
        http.post("/lab/fault", json=fault or {})
        sent = http.post("/lab/send", json={"text": text}).json()
        sent.update(http.get(f"/lab/conversation/{sent['conversation']}").json())
        return sent

    yield send, http, state
    server.should_exit = True
    thread.join(timeout=5)
    http.close()


def public_replies(r):
    return [c["text"] for c in r["chatwoot_calls"] if c["call"] == "messages" and c["status"] == 200
            and not c["private"]]


def handed_off(r):
    return any(c["call"] == "toggle_status" and c["status"] == 200 for c in r["chatwoot_calls"])


def test_baseline_answers_from_the_help_center(lab):
    send, *_ = lab
    r = send()
    assert r["agent_log"][0]["reason"] == "answered"
    assert public_replies(r)[0].startswith("The Pro plan costs EUR 19")


def test_incident_1_model_401_hands_off_at_once(lab):
    send, *_ = lab
    r = send(fault={"anthropic": "401"})
    assert r["agent_log"][0]["reason"] == "model_api_status_401"   # the signal in the agent log
    assert handed_off(r) and r["anthropic_calls_so_far"] == 1      # a 401 is never retried
    assert "passed this conversation to our support team" in public_replies(r)[0]


def test_incident_2_model_429_is_retried_then_handed_off(lab):
    send, *_ = lab
    r = send(fault={"anthropic": "429"})
    assert r["agent_log"][0]["reason"] == "model_rate_limited"
    assert r["anthropic_calls_so_far"] == 3                         # first call + the SDK's 2 retries
    assert handed_off(r)


def test_incident_2b_a_single_429_is_absorbed_by_the_backoff(lab):
    send, *_ = lab
    r = send(fault={"anthropic": "429_once"})
    assert r["agent_log"][0]["reason"] == "answered" and r["anthropic_calls_so_far"] == 2


def test_incident_3_model_timeout_is_retried_then_handed_off(lab):
    send, *_ = lab
    r = send(fault={"anthropic": "timeout"})
    log = r["agent_log"][0]
    assert log["reason"] == "model_api_connection"                 # a timeout is a connection error in the SDK
    assert log["ms"] >= 3000                                        # 3 tries of 1 s each, plus backoff
    assert handed_off(r)


def test_incident_4_broken_webhook_means_no_bot_and_chatwoot_opens_the_conversation(lab):
    send, *_ = lab
    r = send(fault={"webhook": "secret_rotated"})
    assert r["webhook_status"] == 401                               # the agent rejects the signature
    assert r["agent_log"] == []                                     # nothing reached the queue
    assert [c["call"] for c in r["chatwoot_calls"]] == ["chatwoot_opened_after_webhook_failure"]


def test_incident_5_outdated_article_is_answered_until_the_index_is_rebuilt(lab):
    send, http, _ = lab
    assert http.post("/lab/kb/edit", json={"old": "EUR 19 |", "new": "EUR 21 |"}).json()["changed"]
    try:
        stale = send()
        assert "EUR 19" in public_replies(stale)[0]                 # the customer gets the old price
        check = http.get("/lab/kb/check").json()
        assert check == {"in_sync": False, "changed": ["plans-and-pricing"], "missing": [], "removed": []}
        http.post("/lab/kb/reindex")
        assert http.get("/lab/kb/check").json()["in_sync"]
        assert "EUR 21" in public_replies(send())[0]
    finally:
        http.post("/lab/kb/edit", json={"old": "EUR 21 |", "new": "EUR 19 |"})
        http.post("/lab/kb/reindex")


def test_chatwoot_blip_on_hand_off_is_retried(lab):
    send, *_ = lab
    r = send("I want to talk to a person", fault={"chatwoot": "503_once"})
    assert r["agent_log"][0]["reason"] == "human_requested"
    assert [c["status"] for c in r["chatwoot_calls"] if c["call"] == "toggle_status"] == [503, 200]
    assert r["retries"] == [{"http_retry": "chatwoot", "call": "toggle_status", "error": 503}]
    assert "chatwoot_error" not in r["agent_log"][0]


def test_chatwoot_down_is_logged_and_the_reply_is_never_doubled(lab):
    send, *_ = lab
    r = send(fault={"chatwoot": "down"})
    log = r["agent_log"][0]
    assert log["fallback"] == "reply_failed"
    assert log["chatwoot_errors"] == ["reply:HTTPStatusError", "note:HTTPStatusError", "handoff:HTTPStatusError"]
    assert sum(c["call"] == "messages" for c in r["chatwoot_calls"]) == 2  # reply once, note once: no repeat on 503


def parse_http_collection(text: str) -> tuple[dict, list[dict]]:
    """Read lab-07.http the way REST Client does: `@var = value`, `###` separators, `# @name`, a request line,
    headers, a blank line, a body. Enough for this file, not a full implementation."""
    variables, requests = {}, []
    for i, block in enumerate(text.split("###")):
        name, lines = None, []
        for line in block.splitlines()[0 if i == 0 else 1:]:  # the rest of a ### line is its title
            if line.startswith("@") and "=" in line and not lines:
                key, value = line[1:].split("=", 1)
                variables[key.strip()] = value.strip()
            elif line.startswith("# @name "):
                name = line.split()[-1]
            elif line.startswith("#") and not lines:
                continue
            elif lines or line.strip():
                lines.append(line)
        if lines and lines[0].split(" ", 1)[0] in ("GET", "POST"):
            method, url = lines[0].split(" ", 1)
            sep = lines.index("") if "" in lines else len(lines)
            body = "\n".join(lines[sep + 1:]).strip()
            requests.append({"name": name, "method": method, "url": url.strip(), "body": body})
    return variables, requests


def test_the_http_collection_runs_end_to_end(lab):
    """Every request in incidents/lab-07.http, in order, against the simulator: all succeed and the
    expectations written in its comments hold."""
    import json
    import re

    _, http, _ = lab
    http.post("/lab/reset")
    text = (ROOT / "incidents" / "lab-07.http").read_text()
    variables, requests = parse_http_collection(text)
    variables["base"] = str(http.base_url).rstrip("/")
    responses = {}

    def expand(s):
        def value(m):
            key = m.group(1)
            if ".response.body." in key:
                name, field = key.split(".response.body.")
                return str(responses[name][field])
            return variables[key]
        return re.sub(r"\{\{([^}]+)\}\}", value, s)

    results = []
    for req in requests:
        r = http.request(req["method"], expand(req["url"]), content=expand(req["body"]) or None,
                         headers={"Content-Type": "application/json"})
        assert r.status_code == 200, (req["url"], r.status_code)
        if req["name"]:
            responses[req["name"]] = r.json()
        results.append(r.json())
    assert len(requests) == len(re.findall(r"^(GET|POST) ", text, re.M))  # none skipped by the parser
    convs = [x for x in results if "agent_log" in x]
    reasons = [x["agent_log"][0]["reason"] if x["agent_log"] else "webhook_rejected" for x in convs]
    assert reasons == ["answered", "model_api_status_401", "model_rate_limited", "answered", "model_api_connection",
                       "webhook_rejected", "answered", "answered", "human_requested", "answered"]
    assert json.dumps(convs).count("EUR 21") == 1  # only after the reindex
