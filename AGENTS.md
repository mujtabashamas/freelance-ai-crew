# Agent Entry Point

This repository is the engine: code, generic skills and starter templates. It holds no personal data.

Everything about the freelancer lives in a private workspace that git ignores: `workspace/` here, or the folder named in `UPWORK_GTM_WORKSPACE`. Before any Upwork work, read `workspace/AGENTS.md`; it is the authority for job screening, proposals and pricing. If the workspace does not exist, tell the user to run `python3 scripts/init_workspace.py` and follow `SETUP.md`.

## Rules for working in this repository

- Never write personal data into tracked files: no names, account ids, client names, proposals, proof numbers or profile facts outside `workspace/`. Tests use the fixture profile in `automations/upwork/tests/fixtures/workspace/`.
- Never commit credentials, tokens or `.env` contents.
- Personal settings belong in `workspace/config.json`. A new setting gets a neutral default in code and a line in `templates/workspace/config.json` and `SETUP.md`.
- Handoff notes between sessions go in `workspace/agent-updates/`, not in the engine.
- Run `python3 -m pytest automations/upwork/tests tests -q` before committing.

## Rules that do not bend

No auto-apply, no scraping, no browser automation of the account, no fake jobs, no feedback manipulation. A proposal is submitted through Upwork's official MCP only after a full preview and a fresh, interactive `I CONFIRM` for that exact proposal.
