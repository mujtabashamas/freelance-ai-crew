# Agent Entry Point

This repository is the engine for all freelance platforms: code, generic skills and starter templates. It holds no personal data. Each platform stays separate: `automations/<platform>/`, `templates/<platform>/`, `workspaces/<platform>/`. Never mix one platform's rules, proof or settings into another's.

Everything about the freelancer lives in a private workspace that git ignores: `workspaces/upwork/` here, or the folder named in `UPWORK_GTM_WORKSPACE`. Before any Upwork work, read `workspaces/upwork/AGENTS.md`; it is the authority for job screening, proposals and pricing. If the workspace does not exist, tell the user to run `python3 scripts/init_workspace.py` and follow `SETUP.md`.

For Fiverr work, use the `/fiverr` skill and read `workspaces/fiverr/AGENTS.md` first.

## Rules for working in this repository

- Never write personal data into tracked files: no names, account ids, client names, proposals, proof numbers or profile facts outside `workspaces/upwork/`. Tests use the fixture profile in `automations/upwork/tests/fixtures/workspace/`.
- Never commit credentials, tokens or `.env` contents.
- Personal settings belong in `workspaces/upwork/config.json`. A new setting gets a neutral default in code and a line in `templates/upwork/config.json` and `SETUP.md`.
- Handoff notes between sessions go in `workspaces/upwork/agent-updates/`, not in the engine.
- Run `python3 -m pytest automations/upwork/tests tests -q` before committing.

## Rules that do not bend

No auto-apply, no scraping, no browser automation of the account, no fake jobs, no feedback manipulation. A proposal is submitted through Upwork's official MCP only after a full preview and a fresh, interactive `I CONFIRM` for that exact proposal.

## Daily status
At the start of each day run `python3 agentic-status/log.py new`. Mark each task in `agentic-status/tasks.md` as you go (`log.py <task#> x|~|- "what happened"`), record the numbers (`log.py num <key> <value>`) and anything waiting on the owner (`log.py wait "..."`). Format and dashboard: `../agentic-status/README.md`. `agentic-status/` is git-ignored.
