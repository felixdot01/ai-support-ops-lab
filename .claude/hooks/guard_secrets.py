"""PreToolUse hook: block tool calls that would read real secret files.

Claude Code sends the tool call as JSON on stdin. Exit code 2 blocks the call and
shows stderr to the model. `.env.example` files are allowed; real `.env` files,
private keys and the SSH directory are not. A second layer behind the deny rules
in settings.json, because a shell command can reach a file the Read rules miss.
It is a guardrail against mistakes, not a security boundary: the real limits are
file permissions on the server and the credentials an agent is never given.
"""
import json
import re
import sys

SECRET = re.compile(
    r"(^|[\s/'\"=<>|;&(])"  # start of a path or shell word
    r"("
    r"\.env(\.(?!example\b)[\w.-]+)?"  # .env, .env.local, .env.prod (not .env.example)
    r"|[\w.-]*\.pem|[\w.-]*\.key"
    r"|id_(ed25519|rsa|ecdsa)[\w.-]*"
    r"|\.ssh/"
    r")"
    r"(?=$|[\s'\"|;&)<>])",
)
SAFE_COMMANDS = re.compile(r"^\s*(git\s+(add|status|diff|log|show|check-ignore)\b|grep\s+-c\s)")


def blocked_target(tool: str, args: dict) -> str | None:
    if tool == "Bash":
        cmd = args.get("command", "")
        if SAFE_COMMANDS.match(cmd) and not re.search(r"[;&|`$<>]", cmd):
            return None
        m = SECRET.search(cmd)
        return m.group(2) if m else None
    for key in ("file_path", "path", "glob"):
        value = args.get(key) or ""
        m = SECRET.search(" " + value)
        if m:
            return m.group(2)
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    target = blocked_target(event.get("tool_name", ""), event.get("tool_input") or {})
    if target:
        print(
            f"Blocked by guard_secrets: '{target}' looks like a secret file. "
            "Never read or print real .env files or keys; use .env.example or ask the maintainer.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
