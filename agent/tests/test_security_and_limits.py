import hashlib
import hmac

from hefstai_agent.limits import DailyBudget, SlidingWindowLimiter
from hefstai_agent.security import SeenKeys, verify_signature

SECRET = "s3cret"
BODY = b'{"event":"message_created"}'


def sign(body=BODY, ts="1000", secret=SECRET):
    return "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def test_valid_signature_is_accepted():
    assert verify_signature(SECRET, BODY, "1000", sign(), now=1010)


def test_wrong_secret_tampered_body_and_bad_header_are_rejected():
    assert not verify_signature(SECRET, BODY, "1000", sign(secret="other"), now=1010)
    assert not verify_signature(SECRET, BODY + b" ", "1000", sign(), now=1010)
    assert not verify_signature(SECRET, BODY, "1000", sign().removeprefix("sha256="), now=1010)
    assert not verify_signature(SECRET, BODY, None, sign(), now=1010)
    assert not verify_signature(SECRET, BODY, "abc", sign(), now=1010)
    assert not verify_signature("", BODY, "1000", sign(secret=""), now=1010)


def test_stale_or_future_timestamp_is_rejected():
    assert not verify_signature(SECRET, BODY, "1000", sign(), tolerance_seconds=300, now=1301)
    assert not verify_signature(SECRET, BODY, "1000", sign(), tolerance_seconds=300, now=699)


def test_seen_keys_drop_duplicates_and_expire():
    seen = SeenKeys(ttl_seconds=60)
    assert not seen.seen_before("m1", now=0)
    assert seen.seen_before("m1", now=30)
    assert not seen.seen_before("m1", now=100)


def test_sliding_window_limit():
    lim = SlidingWindowLimiter(limit=2, window_seconds=60)
    assert lim.allow("c", now=0) and lim.allow("c", now=1)
    assert not lim.allow("c", now=2)
    assert lim.allow("other", now=2)
    assert lim.allow("c", now=61)


def test_daily_budget():
    b = DailyBudget(budget_usd=0.001, price_input_per_mtok=0.10, price_output_per_mtok=0.50)
    assert not b.exhausted()
    cost = b.record(1000, 200)  # 0.0001 + 0.0001
    assert abs(cost - 0.0002) < 1e-12
    b.record(10_000, 0)
    assert b.exhausted()
