import hashlib
import hmac

import pytest

from hefstai_agent import identity


def test_hash_matches_the_chatwoot_recipe():
    # same as the SDK samples: Node crypto.createHmac('sha256', key).update(message).digest('hex')
    expected = hmac.new(b"test-token-not-real", b"cus_001", hashlib.sha256).hexdigest()
    assert identity.identifier_hash("test-token-not-real", "cus_001") == expected
    assert len(expected) == 64 and expected == expected.lower()


def test_hash_depends_on_token_and_identifier():
    a = identity.identifier_hash("token-a", "cus_001")
    assert a != identity.identifier_hash("token-b", "cus_001")
    assert a != identity.identifier_hash("token-a", "cus_002")


@pytest.mark.parametrize("token,ident", [("", "cus_001"), ("t", ""), ("t", "cus 001"), ("t", "x" * 129),
                                         ("t", "cus_001\n")])
def test_rejects_empty_token_and_odd_identifiers(token, ident):
    with pytest.raises(ValueError):
        identity.identifier_hash(token, ident)


def test_cli_reads_the_token_from_the_environment_and_never_prints_it(monkeypatch, capsys):
    monkeypatch.setenv("CHATWOOT_HMAC_TOKEN", "test-token-not-real")
    monkeypatch.setattr(identity.getpass, "getpass", lambda prompt: pytest.fail("no prompt when the env var is set"))
    assert identity.main(["cus_001"]) == 0
    out = capsys.readouterr()
    assert out.out.strip() == identity.identifier_hash("test-token-not-real", "cus_001")
    assert "test-token-not-real" not in out.out + out.err


def test_cli_prompts_with_hidden_input_without_the_env_var(monkeypatch, capsys):
    monkeypatch.delenv("CHATWOOT_HMAC_TOKEN", raising=False)
    monkeypatch.setattr(identity.getpass, "getpass", lambda prompt: "typed-token")
    assert identity.main(["cus_002"]) == 0
    assert capsys.readouterr().out.strip() == identity.identifier_hash("typed-token", "cus_002")


def test_cli_usage_errors(capsys):
    assert identity.main([]) == 2
    assert identity.main(["a", "b"]) == 2
