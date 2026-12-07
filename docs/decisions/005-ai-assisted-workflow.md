# Decision 005: AI-assisted development workflow

Date: December 2026. Status: accepted (first phase).

## Context

AI coding agents write most of the code and docs in this lab. Until now an agent could only see the repository: the maintainer ran every test, build, deploy and diagnosis command on the VPS by hand and pasted results back. That kept production safe but made every feedback loop slow, and copying long commands by hand is itself a risk (typos, secrets pasted into a chat). Tests only ran on the VPS, there was no CI and no persistent context file for agents.

The goal is more autonomy for the agent without giving it shell or root on the server, without new monthly costs and without taking the hands-on learning away from the maintainer.

## Options considered

| Option | Outcome |
|---|---|
| Keep the manual loop | Safe, but slow, and nothing checks a pull request |
| Give the agent an SSH user with shell, `sudo` or the `docker` group | Rejected: the `docker` group is equivalent to root, and a prompt injection in a ticket or a web page could reach production |
| Third-party SSH or database MCP servers | Rejected: they expose a free shell or SQL and add an unaudited dependency |
| **Context files, CI, then a narrow command gate on the VPS, in phases** | **Chosen** |

## Decision

1. **Context**: `AGENTS.md` (tool-neutral rules and commands), `CLAUDE.md` (imports it, Claude Code specifics) and [architecture.md](../architecture.md) as the single current design.
2. **Guardrails on the agent side**: versioned Claude Code permissions (`.claude/settings.json`) that ask before `git push` and deny reading secrets, plus a hook that blocks reading real `.env` and key files.
3. **CI on every pull request**: tests with a throwaway pgvector database, ruff, bandit, pip-audit, gitleaks and the Docker builds. No production secrets in CI.
4. **Later phases, each with its own pull request and the maintainer's approval**: automated backups with a tested restore, pinned image versions, then a `claude-ops` user whose SSH key can only run a fixed `lab-ops` command (read-only diagnostics first; deploy and rollback later, approved every time).

## Consequences

- Agents start each session with the same rules and commands, and pull requests show green or red before review.
- Nothing in this phase gives an agent any access to the VPS, the databases or production credentials.
- Merges, deploys, paid evaluations, secret rotation and repository settings stay with the maintainer.
- The repository is meant to become public; history was scanned with gitleaks before that (no findings) and CI keeps scanning every change.
- Revisit after the read-only gate has run for a while: if its audit log shows only safe use, consider the deploy subcommand.
