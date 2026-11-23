# Upwork GTM

A working system for finding, screening and bidding on Upwork jobs with Claude Code and Upwork's official MCP server. It was built for one freelancer's daily use and split so that anyone can run it with their own profile.

What it does:

- **Job sweep.** Searches your saved lanes every few minutes, rejects weak jobs with cheap checks first (budget, country, client hiring record, feedback the client gives), scores the rest, and posts the ones worth a bid to Slack.
- **`/proposal` skill.** Pulls a job's live record, reports Apply, Consider or Skip with a score, drafts a cover letter in your voice from your verified proof, and prepares the submission preview.
- **`/uma` skill.** Reads your profile the way Upwork's search and Uma matching do: rank probes, a scored audit, and what to change.

What it never does: apply on its own. A proposal goes out only after you see the full preview and type `I CONFIRM` for that exact proposal. There is no scraping and no browser automation of your account.

## How it is laid out

| Path | In git? | What it holds |
|---|---|---|
| `automations/upwork/` | yes | The sweep, Slack alerts, setup scripts and tests |
| `.claude/skills/` | yes | The generic `/proposal` and `/uma` skills |
| `templates/workspace/` | yes | Starter files for a new workspace |
| `scripts/init_workspace.py` | yes | Creates your workspace from the templates |
| `tools/`, `tests/` | yes | A small offline tracker for searches and proposal outcomes |
| `workspace/` | **no** | Everything about you: rules, profile facts, proof, proposals, tracking, `config.json` |

Your personal data never enters this repository. `workspace/` is ignored by git, and the tests run against a made-up fixture profile.

## Quick start

```bash
git clone https://github.com/mujtabashamas/upwork-gtm.git
cd upwork-gtm
python3 scripts/init_workspace.py --name "Your Name" --country "Your Country"
```

Then follow [SETUP.md](SETUP.md): connect the Upwork MCP, fill in the workspace, and start the sweep.

## Requirements

- Claude Code, signed in
- Upwork's official MCP server connected to your Upwork account
- Python 3.11 or newer and Node.js 20 or newer
- A Slack workspace, if you want alerts (optional for the skills)

## Status

This is one person's working setup, shared as is. Upwork's MCP and its rate limits change, so expect to adjust searches and thresholds. Read Upwork's terms before automating anything, and keep the confirm-before-submit rule.
