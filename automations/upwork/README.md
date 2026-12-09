# Upwork Automation

The sweep runs automatically every 15 minutes through a systemd user timer, and once on wake
for any interval missed while the machine slept. It searches the saved lanes plus Upwork's
personalized feed, drafts proposals with Claude, and sends ready jobs to Slack. It never submits
a proposal: submission is a separate, job-specific Slack approval action.

```bash
python3 automations/upwork/setup_linux_sweep.py            # install and start the 15-minute timer
python3 automations/upwork/setup_linux_sweep.py --remove   # stop and remove it
systemctl --user list-timers aiovix-upwork-sweep.timer     # next run
journalctl --user -u aiovix-upwork-sweep.service -f        # live log
```

Each run covers everything since the last successful run (up to 12 hours). Runs with no new
candidate jobs skip Claude and cost nothing. Scheduled sweeps use `claude_model` from
`workspaces/upwork/config.json` (Sonnet 5.5, capped by `evaluator_max_budget_usd`). The owner removed the former
`scheduled_workflow_approved` switch on 2026-09-29.

This directory contains the executable Upwork automation. It uses the strategy, proof, proposal,
and tracking material in the private `workspaces/upwork/` folder while keeping machine-specific runtime data here.

## What It Does

Job scoring and proposal drafting run through the Claude Code CLI (`claude -p` with read-only
`Read`, `Grep`, and `Glob` tools, no MCP servers, and structured JSON output), so the evaluator can
read `workspaces/upwork/AGENTS.md`, the proof vault, and the `/proposal` skill. Codex is no longer used.
Search lanes use precise title and skill searches defined in each lane's `MCP searches` block.


- Searches the configured Upwork feeds and retrieves live job and client details.
- Applies the current qualification, proof, competition, eligibility, and pricing rules.
- Sends only submission-ready `Apply` opportunities to Slack.
- Builds a live proposal preview through Upwork's official MCP.
- Requires a proposal-specific Slack confirmation before submission.

The on-demand search command cannot submit a proposal by itself.

## Top-Down Filters

A job leaves the sweep at the first stage that proves it cannot become an Apply, so the slow
steps only see survivors. The log line `Filter funnel:` and `filter_funnel` in the snapshot
show how many jobs each reason removed.

1. **Search stage (free).** Posting age against the cutoff, and each lane's title exclusions.
2. **Row stage (no extra request).** In this order: already applied, excluded client country,
   payment not verified, posted hourly ceiling
   below `minimum_hourly_rate_usd` or fixed budget below `minimum_fixed_budget_usd`, a blocked
   term in the title, snippet or skill tags (`prefilter_blocked_terms`, default list in
   `run_sweep.py`), client rating below `prefilter_min_client_rating` with three or more
   reviews, and no delivery-relevant term at all.
3. **Record stage (one request per job, no model).** Not eligible to apply, a required location
   that excludes the freelancer's country, a client who rarely hires, a stated country or agency preference,
   client already hired, and the activity limits for clients who are not proven hirers (see
   "Client Hiring Record And Activity"). A job that is ineligible only because the Connects
   balance is below its cost is kept.
4. **Evaluator.** Claude scores and drafts only for jobs that passed stages 1 to 3.

Jobs with no posted budget are kept by default (they end in Review). Set
`prefilter_require_budget` to `true` to drop them at the row stage.

## Early Alerts

Switched off on 2026-11-17 (`early_alerts: false`): the owner wants only jobs that pass scoring.
The description below applies if it is turned back on.

The owner does not wait for a run to finish. As soon as a job passes the local filters (stages
1 to 3 above), the sweep posts a short Slack heads-up marked "not scored yet" with the link,
age, budget, proposal tier, client facts, invites and interviews, and Connects cost. Scoring
and drafting continue, and a qualifying job then gets the full card as before. Each job is
announced once (`notified_early_job_ids` in `runtime/state.json`), newest first, up to
`maximum_early_alerts_per_run`. Set `early_alerts` to `false` in `workspaces/upwork/config.json` to turn them off.
Dry runs and the on-demand command do not send them.

## Run the Complete Workflow On Demand

Install the local MCP client once, then run one or more saved-search lanes when you choose:

```bash
npm ci --omit=dev --prefix automations/upwork/mcp-client
automations/upwork/upwork-on-demand --search 08
automations/upwork/upwork-on-demand --search 01 --search 08
automations/upwork/upwork-on-demand --all
```

Search IDs are the two-digit headings in
`workspaces/upwork/current/07-tracking/saved-searches-v1.md`. The default lookback is 12 hours. Use
`--lookback-hours N` for a shorter window or `--dry-run` to evaluate and save the report without
posting qualified jobs to Slack.

Each run performs this complete path:

1. Query the explicitly selected Upwork saved-search lanes.
2. Retrieve full posting and client details and deduplicate the results.
3. Apply the configured eligibility, budget, client-quality, proof, and competition gates.
4. Generate a tailored proposal draft for each qualified job.
5. Save the local report and send new qualified `Apply` cards to Slack without repeating jobs
   already alerted on an earlier run.
6. When `Make proposal` is clicked, prepare the official Upwork preview.
7. Show the full proposal, price, Connects, and boost in Slack; submit only after the authorized
   user gives the fresh approval required for that exact proposal.

You can also ask Claude, “Run Upwork automation search 08” or “Run all Upwork automation lanes.”
That request invokes the same command once; it does not create a schedule.

## Scheduled Alerts On This Mac

Owner decision, 2026-11-19: the sweep is alert-only and starts by itself.

```bash
python3 automations/upwork/manual_control.py install     # starts at every login, runs on the configured interval
python3 automations/upwork/manual_control.py uninstall   # remove it
python3 automations/upwork/manual_control.py status
python3 automations/upwork/run_sweep.py                 # one sweep now, ignoring the time windows
tail -f automations/upwork/runtime/manual-sweep.stderr.log
```

`start` calls `manual_control.py install`, which writes one plist,
`~/Library/LaunchAgents/com.aiovix.upwork-sweep.plist`, and loads it. launchd runs
`run_sweep.py --scheduled` every `interval_seconds` (600). With `--scheduled` the sweep exits at
once outside `active_windows` in `workspaces/upwork/config.json` (times are read in `active_windows_timezone`).
The first run of a window covers everything posted since the last completed run, up to 12 hours.
launchd cannot run while the Mac is asleep or shut down; a missed run fires once on wake.

`alerts_only: true` removes the "Make proposal" button from the Slack card. The Slack approval
listener is not installed in this mode; the owner opens the job and submits his own proposal.
A draft is still written into the saved report, and a draft that fails the copy checks no longer
blocks the alert.

`manual_control.py start|stop` remains as the session-only mode (plists under
`runtime/manual-launchd/`, approval listener included). It refuses to start while the login
plist is installed.

## Client Hiring Record And Activity

Added 2026-11-19 from a study of 113 live job posts. The record stage
reads `client_record` on the full job record:

- `proven`: `jobs_posted` of 5 or more (`hire_rate_minimum_posts`) and `hire_rate_percent` of 40
  or more (`minimum_client_hire_rate_percent`). Interviews, invites and a proposal tier above
  `prefilter_max_proposals` do not reject the job.
- `low`: 5 or more posts and a lower rate. Rejected as "client rarely hires".
- `new`: fewer than 5 posts. Rejected when already interviewing or above the proposal cap;
  invites do not reject.
- `unknown`: no record returned. The old limits apply, including `maximum_client_invites`.

Also rejected at this stage: a description or qualification that restricts the job to another
country, region or agencies, and one invite with no interviews on a fixed job under
`invite_pattern_small_fixed_usd` from an established client. The proposal cap moved here from
the row stage, so jobs at 50+ proposals now cost one record request each.

The card shows the hiring record and a boost line (worth it only for a proven hirer's post
under an hour old). Drafts are capped at `maximum_proposal_words` (250).

## Ubuntu Slack Listener (No Scheduled Sweep)

On Linux, the interactive Slack approval listener can run as a `systemd --user` service
without starting the Upwork job sweep. This does not enable scheduled search, scoring, or
stored job reports. It requires Slack app Socket Mode, interactivity, and the required
bot/app tokens. Configure the values with hidden prompts; do not pass secrets as command
arguments or commit them:

```bash
python3 automations/upwork/setup_linux_slack.py
systemctl --user status aiovix-upwork-slack.service --no-pager
```

The script stores credentials in `~/.config/aiovix/upwork-slack.env` with mode `0600`
and installs a user service under `~/.config/systemd/user/`. To stop and disable it:

```bash
systemctl --user disable --now aiovix-upwork-slack.service
```

The setup also installs the local Upwork MCP client dependencies used by on-demand runs. The
listener only handles interactive Slack actions. Any proposal submission still requires a
fresh, proposal-specific approval from the configured Slack approver.

## One-Shot Manual Search

Run exactly one saved search when you choose; it shows up to 10 newest matching results in the
terminal and does not save the MCP response, send job details to Slack, score/rank results with
AI, prepare a proposal, or submit anything:

```bash
python3 automations/upwork/manual_job_search.py --search 08
```

Search IDs are the two-digit headings in `workspaces/upwork/current/07-tracking/saved-searches-v1.md`.
You can also ask Claude to run one specific search, for example, “Run Upwork search 08.” Each
invocation makes one user-directed MCP search only. Review the returned posting yourself, then
request a separate review or proposal draft for a specific job if wanted.

## Requirements

- Linux for the current on-demand runner and `systemd --user` Slack listener, or macOS with
  Keychain and LaunchAgents for the legacy service installers
- Python 3.11 or newer
- Node.js 22 and npm
- Claude Code CLI installed and authenticated (`claude` on PATH, or `CLAUDE_BIN` set)
- Upwork MCP authorized for the local collector (`automations/upwork/mcp-client`)
- A Slack app with Socket Mode, interactivity, `connections:write`, and `chat:write`
- A Slack Incoming Webhook for the fallback notification path

## Prepare the Complete Private Bundle

On the current Mac, package the complete tracked automation, workspace material,
setup instructions, and five retained Slack Keychain values:

```bash
python3 automations/upwork/export_complete_bundle.py
```

This creates:

```text
automations/upwork/private/upwork-automation-complete.zip
```

This is one Upwork automation bundle. It contains the executable automation, qualification and
proposal material, setup instructions, Slack webhook, bot token, Socket Mode app token, channel
ID, and authorized approver ID. It is deliberately ignored by Git. Transfer it privately to the
same path on the destination Mac and delete both copies after setup if they are no longer needed.

## Set Up Another Mac

From the repository root:

```bash
git pull
python3 automations/upwork/setup_machine.py \
  --bundle automations/upwork/private/upwork-automation-complete.zip
```

The setup command validates the bundle, stores all five Slack values in the destination Mac's
Keychain, ensures the Upwork MCP entry exists, installs dependencies, starts both LaunchAgents,
and runs the automated checks. If Upwork needs authorization, run `/mcp` in Claude Code and authenticate `upwork` and
repeat the setup command.

To import credentials without starting either background service:

```bash
python3 automations/upwork/setup_machine.py \
  --bundle automations/upwork/private/upwork-automation-complete.zip \
  --credentials-only
```

The automation uses Upwork MCP for marketplace discovery and proposal operations. Slack delivery
is part of the same automation and uses the included token-based Slack app. A separate Slack MCP
connection is not required for job alerts, proposal previews, approval buttons, or submission.

Use these checks after installation:

```bash
python3 automations/upwork/install_slack_approval.py --check
python3 automations/upwork/run_sweep.py --notify-test
python3 automations/upwork/run_sweep.py --dry-run
launchctl print gui/$(id -u)/com.aiovix.upwork-sweep
launchctl print gui/$(id -u)/com.aiovix.upwork-slack-approval
```

## Manual Commands

```bash
python3 automations/upwork/run_sweep.py --dry-run --lookback-hours 12
python3 automations/upwork/proposal_submission.py review JOB_ID
python3 automations/upwork/proposal_submission.py prepare JOB_ID --no-attachments --auto-highlights
python3 automations/upwork/proposal_submission.py set-boost CONNECTS
python3 automations/upwork/proposal_submission.py set-amount USD_AMOUNT
python3 automations/upwork/proposal_submission.py confirm
python3 automations/upwork/proposal_submission.py discard
```

## Local-Only State

`runtime/` contains reports, deduplication state, logs, proposal previews, and submission receipts.
`slack-app/node_modules/` contains installed dependencies. Both are ignored by Git and must remain
machine-local. The `private/` directory and `*.env.zip` files are also ignored and must never be
committed. Transfer the environment ZIP through a private channel, not Git.

## Remove Services

```bash
python3 automations/upwork/install.py --uninstall
python3 automations/upwork/install_slack_approval.py --uninstall
```

Uninstalling the services intentionally retains Keychain credentials.

## Quick Jobs And The Client-Feedback Gate

Owner decision, 2026-11-23. Settings in `workspaces/upwork/config.json`:

- `minimum_fixed_budget_usd` (100): the fixed-price floor at the row stage.
- `quick_job_fixed_usd` (500): a fixed job under this is a quick job. It needs a proven hirer, and it is dropped once its proposal tier is above `quick_job_max_proposals` (20, which in practice means the 50+ tier).
- `minimum_client_feedback_given` (4.5) and `client_feedback_minimum_samples` (3): a client whose closed contracts in the job record average under 4.5 in feedback given to freelancers is dropped, whatever the budget. Upwork returns a sample of the client's history, so this is a sample average.

To go back to the earlier behaviour, set `minimum_fixed_budget_usd` to 500 and `minimum_client_feedback_given` to 0.
