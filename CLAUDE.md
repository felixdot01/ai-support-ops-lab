# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- Project permissions and a secret-file guard hook are in [`.claude/settings.json`](.claude/settings.json). Do not widen them in a session; propose changes in a pull request.
- The guard hook ([`.claude/hooks/guard_secrets.py`](.claude/hooks/guard_secrets.py)) blocks reading real `.env` files and key files. If it blocks a legitimate action, explain why and ask; never work around it.
- Workflow and access model for AI-assisted work: [Decision 005](docs/decisions/005-ai-assisted-workflow.md).
