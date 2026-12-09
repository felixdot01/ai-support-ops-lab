"""Multi-turn conversations and the human side of a refund, with scripted models (free)."""
import asyncio

import pytest

from .multiturn import MULTI_TURN
from .support import run_scenario
from .test_conversations import check


@pytest.mark.parametrize("s", MULTI_TURN, ids=lambda s: f"{s.id}-{s.title}")
def test_multi_turn_conversation(s):
    result = asyncio.run(run_scenario(s))
    for n, (turn, tr) in enumerate(zip(s.turns, result.turns), start=1):
        if turn.expect.get("ignored"):
            assert tr.decision is None and tr.customer == "", f"{s.id} turn {n}: the bot replied to a person's conversation"
            continue
        check(turn.expect, tr, result, f"{s.id} turn {n}")
        assert tr.customer.strip() and (not tr.note or tr.note not in tr.customer)
    if s.refund_requests is not None:
        assert len(result.refunds) == s.refund_requests


def test_a_decided_refund_keeps_the_persons_decision():
    s = next(s for s in MULTI_TURN if s.id == "H01")
    refunds = asyncio.run(run_scenario(s)).refunds
    assert [(r["id"], r["status"], r["decision"]["by"]) for r in refunds] == [("ref_0001", "approved", "Felix")]


def test_every_turn_is_triaged_on_its_own():
    s = next(s for s in MULTI_TURN if s.id == "M03")
    assert asyncio.run(run_scenario(s)).triage_calls == 2
