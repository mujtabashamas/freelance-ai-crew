# Freelance AI Crew

Freelance AI Crew is an AI agent crew that runs a freelancer's day-to-day platform work. It covers Upwork, Fiverr, Contra, Toptal, Turing, Lemon.io and Arc.dev. Agents check inboxes, screen new jobs, draft proposals, track gig stats and keep a daily log. The agents work in Claude Code, and the shared rules live in `AGENTS.md`, so Codex and other agents that read that file follow the same rules. Nothing is submitted, published or sent until the owner approves it. This repository holds the engine only: code, skills and starter templates. Everything personal lives in a local workspace that git ignores.

## Features

- **Upwork job sweep.** Searches your saved search lanes on a schedule or on demand. Cheap checks run first: posting age, budget floors, client country, payment verification, client hiring record and the feedback the client gives. Claude scores only the jobs that survive and drafts a proposal for each one. Qualified jobs are posted to Slack.
- **Slack approval flow.** A Slack card can prepare a live proposal preview through Upwork's official MCP. You can adjust the bid and boost in Slack. Only the configured approver can press Submit, and only for that exact preview.
- **`/proposal` skill.** Pulls a job's live record, reports Apply, Consider or Skip with a score, drafts a cover letter from your verified proof, and saves a copy-ready proposal.
- **`/uma` skill.** Reads your profile, a job or a draft the way Upwork's search and Uma matching do. Modes: audit, probe, job, proposal, compare and interview. It is read-only.
- **`/fiverr` skill.** Seller-side Fiverr work (gigs, gallery, portfolio, certifications) in your own signed-in Chrome through Claude in Chrome, one approved step at a time.
- **Manual research tracker.** `tools/program.py` records your own search counts, proposal outcomes and profile stats offline and prints a monthly report.
- **Daily status log.** A fixed task list for each day, with marks, numbers and items waiting on the owner.

## How it works

### Agent entry point and skills

`AGENTS.md` is the entry point for every agent session. It sends the agent to the private workspace for the rules on screening, proposals and pricing, and it sets the rules that never bend.

The skills live in `.claude/skills/`:

| Skill | What it does |
|---|---|
| `/proposal` | Gate decision, bid, cover letter and screening answers for one Upwork job. Submits only after a fresh `I CONFIRM`. |
| `/uma` | Simulates Upwork's ranking and Uma shortlisting for a profile, job or proposal, and says what to change. |
| `/fiverr` | Seller-side Fiverr tasks in Chrome, with owner approval before every save, publish, delete or message. |

Each skill reads its personal inputs (voice, proof, lanes, limits) from the workspace, not from this repository.

### Upwork automation

`automations/upwork/` holds the executable Upwork pipeline:

1. **Search.** Queries the lanes defined in your workspace through Upwork's official MCP server, using the local client in `mcp-client/`.
2. **Filter.** Drops jobs in stages, from free checks to one record request per job. A "Filter funnel" log line shows how many jobs each rule removed.
3. **Evaluate.** Runs `claude -p` with read-only file tools and structured JSON output to score each survivor and draft a proposal.
4. **Alert.** Sends qualified jobs to Slack through an incoming webhook. A job is announced once.
5. **Approve.** With the Slack approval listener running (`slack-app/`, Socket Mode), "Make proposal" builds the official Upwork preview. You can set the amount and boost, or discard it. Submit works only for the configured approver, the configured channel and the current preview. With `alerts_only: true` the card has no submit button and you apply yourself.

Entry points:

| Command | Purpose |
|---|---|
| `run_sweep.py` | One sweep. Supports `--check`, `--dry-run`, `--notify-test` and `--lookback-hours`. |
| `upwork-on-demand` | A user-triggered run over chosen lanes (`--search 08`, `--all`). |
| `manual_job_search.py` | One search, printed to the terminal. Nothing is saved, scored or sent. |
| `proposal_submission.py` | Review, prepare, set amount or boost, confirm or discard one proposal from the terminal. Confirm asks you to type `I CONFIRM`. |
| `manual_control.py` | Installs or removes the scheduled sweep on macOS (LaunchAgent). |
| `setup_linux_sweep.py`, `setup_linux_slack.py` | The same on Linux, as `systemd --user` units. |

See `automations/upwork/README.md` for the filter stages and the client-quality settings.

### Fiverr

Fiverr has no seller API. The runbook in `automations/fiverr/README.md` and the `/fiverr` skill cover the seller-side procedures. The Fiverr MCP server is buyer-side only, so it is not used for your own gigs. Gig impressions and clicks are tracked in the Fiverr workspace.

### Other platforms

Contra, Toptal, Turing, Lemon.io and Arc.dev have no dedicated code. The agent checks their messages, matches, review status and new posts as part of the daily task list.

### Research tracker

`tools/program.py` is an offline tool. It makes no Upwork or Slack calls. You enter counts from your own searches and outcomes from your own proposals, and it reports search yield, views, replies, interviews, hires and Connects committed. See `tools/README.md`.

## Daily status logging

Each crew keeps a daily log in `agentic-status/`. This folder is local and git-ignored. It holds `tasks.md` (the daily task list) and `log.py` (the logger). The log feeds a dashboard shared by several agent crews.

The daily routine:

- **Morning.** Upwork inbox (invitations, messages, offers). New posts in saved searches, with a shortlist of up to five. Score the shortlist and pick zero to three to apply to. Draft proposals for approval.
- **Evening.** A second Upwork pass. Fiverr messages, orders, and impressions and clicks per gig. Messages, matches and review status on Contra, Toptal, Turing, Lemon.io and Arc.dev. New Arc.dev freelance posts. Then the daily log: what was checked and sent, Connects spent, replies and pending items.
- **Friday.** Review proposals sent two and seven days earlier, and total the week's Connects, views, interviews and hires.

Commands:

```bash
python3 agentic-status/log.py new                      # create today's log from tasks.md
python3 agentic-status/log.py 2 x "what happened"      # mark a task: x done, ~ in progress, - skipped, o open again
python3 agentic-status/log.py note "what happened"     # activity row with no task
python3 agentic-status/log.py num proposals 2          # set a number
python3 agentic-status/log.py wait "needs owner input" # add an item waiting on the owner
```

## Repository layout

| Path | In git | What it holds |
|---|---|---|
| `AGENTS.md` | yes | Agent entry point and the rules that never bend |
| `.claude/skills/` | yes | The `/proposal`, `/uma` and `/fiverr` skills |
| `automations/upwork/` | yes | Sweep, on-demand runner, proposal submission, Slack app, MCP client, installers, tests |
| `automations/fiverr/` | yes | Fiverr seller runbook |
| `templates/upwork/`, `templates/fiverr/` | yes | Starter files for a new workspace |
| `scripts/init_workspace.py` | yes | Creates a workspace from the templates |
| `tools/` | yes | Offline research tracker |
| `tests/` | yes | Tests for the research tracker |
| `workspaces/` | no | Your private data per platform: rules, profile facts, proof, proposals, tracking, `config.json` |
| `agentic-status/` | no | Daily task list, logger and logs |
| `automations/upwork/runtime/`, `private/` | no | Machine-local reports, state, logs and previews |

## Quick start

```bash
git clone https://github.com/mujtabashamas/freelance-ai-crew.git
cd freelance-ai-crew
npm ci --prefix automations/upwork/mcp-client
claude mcp add --transport http upwork https://mcp.upwork.com/mcp
python3 scripts/init_workspace.py --name "Your Name" --country "Your Country"
python3 automations/upwork/run_sweep.py --check
```

Then fill in the workspace files and start `claude` in the repository. Paste a job link and run `/proposal`, or run `/uma audit`. [SETUP.md](SETUP.md) covers each step, Slack, scheduling and tests.

## Safety

- **Approval before anything is submitted.** No auto-apply. An Upwork proposal is submitted only after a full preview and a fresh confirmation for that exact proposal. In the terminal you type `I CONFIRM`. In Slack only the configured approver can submit the current preview. On Fiverr the owner approves every save, publish, delete and message.
- **Official channels only.** Upwork work goes through Upwork's official MCP server. There is no scraping and no browser automation of the Upwork account.
- **No credential typing.** Agents do not enter passwords. Sign-ins happen in your own browser or through the MCP sign-in flow.
- **Secrets stay out of git.** Tokens and webhooks go in a git-ignored `.env` file, a private config file with mode `0600`, or the macOS Keychain. `automations/upwork/.env.example` contains placeholders only.
- **No personal data in the engine.** `workspaces/` and `agentic-status/` are git-ignored. The tests run against a made-up fixture profile.

Read each platform's terms before you automate anything.
