"""Chatwoot widget identity validation: the identifier_hash that proves a contact id came from our own site.

Without it, anyone who controls the widget can call setUser with any identifier, and the agent would read that
customer's account from the business API (Lab 4, limitation 7). With "Require identity validation" turned on in
the inbox, Chatwoot rejects a contact whose hash is missing or wrong, so the identifier the agent sees is one our
backend signed.

    identifier_hash = hex(HMAC-SHA256(key=inbox HMAC token, message=identifier))   # Chatwoot website SDK docs

The hash must be computed on the server that renders the page, never in the browser: the HMAC token is a secret
(the website token in the widget snippet is public, the HMAC token is not). For a manual test from a terminal:

    python -m hefstai_agent.identity cus_001        # asks for the token with hidden input, prints the hash

The token is read from the CHATWOOT_HMAC_TOKEN environment variable or typed at a hidden prompt; it is never
taken from the command line (it would land in the shell history and the process list) and never printed.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import sys

IDENTIFIER = re.compile(r"[A-Za-z0-9_.@:+-]{1,128}")


def identifier_hash(hmac_token: str, identifier: str) -> str:
    if not hmac_token:
        raise ValueError("empty HMAC token")
    if not IDENTIFIER.fullmatch(identifier):
        raise ValueError("identifier must be 1-128 characters: letters, digits and _ . @ : + -")
    return hmac.new(hmac_token.encode("utf-8"), identifier.encode("utf-8"), hashlib.sha256).hexdigest()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m hefstai_agent.identity IDENTIFIER   (token from CHATWOOT_HMAC_TOKEN or a hidden prompt)",
              file=sys.stderr)
        return 2
    token = os.environ.get("CHATWOOT_HMAC_TOKEN") or getpass.getpass("Inbox HMAC token (input hidden): ")
    try:
        print(identifier_hash(token.strip(), args[0]))
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
