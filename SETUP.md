# Setup

About 30 minutes. Steps 1 to 4 are enough for the `/proposal` and `/uma` skills; steps 5 and 6 add the scheduled sweep and Slack alerts.

## 1. Install the basics

- [Claude Code](https://claude.com/claude-code), signed in.
- Python 3.11+ and Node.js 20+.
- Clone this repository and open a terminal in it.

```bash
cd automations/upwork/mcp-client && npm ci && cd ../../..
```

## 2. Connect Upwork's MCP server

Add Upwork's official MCP server to Claude Code and sign in with your Upwork account:

```bash
claude mcp add --transport http upwork https://mcp.upwork.com/mcp
```

Start `claude` in this folder, run `/mcp`, and complete the Upwork sign-in. Then ask Claude: "list my Upwork accounts". Note your freelancer `org_uid`. If you also have a client account, note that one too; the `/uma` rank probes use it to read public search results.

## 3. Create your workspace

```bash
python3 scripts/init_workspace.py --name "Your Name" --country "Your Country" --org-uid YOUR_FREELANCER_ORG_UID
```

This copies the starter files into `workspaces/upwork/`, which git ignores. Running it again never overwrites your files.

To keep the workspace somewhere else (for example in its own private repository), set `UPWORK_GTM_WORKSPACE=/path/to/folder` in your shell profile and pass `--workspace` the same path.

## 4. Fill in the workspace

Work through these in order. Every `[BRACKETED]` value needs replacing.

| File | What to put in it |
|---|---|
| `workspaces/upwork/config.json` | Your org id, name, sign-off, country, rate and floors, alert score, active hours and timezone, excluded client countries |
| `workspaces/upwork/AGENTS.md` | Your profile facts, positioning and pricing rules |
| `workspaces/upwork/current/08-knowledge-base/current-profile-facts.md` | What your live profile says today |
| `workspaces/upwork/current/08-knowledge-base/verified-proof-vault.md` | Each project you may cite, with numbers you can back up |
| `workspaces/upwork/current/08-knowledge-base/portfolio-links.md` | Live links you are allowed to show |
| `workspaces/upwork/current/07-tracking/saved-searches-v1.md` | Your search lanes. Keep the headings and `MCP searches` blocks |
| `workspaces/upwork/sweep-lanes.md` | One paragraph telling the scorer which lanes you favour |
| `workspaces/upwork/skills/proposal.md` | Your voice, lanes and limits |
| `workspaces/upwork/skills/proposal-examples.md` | Two to four of your own letters that earned replies |

Settings worth understanding in `config.json`:

- `proof_names`: project names from your proof vault. The sweep checks that a drafted letter cites one. Leave empty to skip the check.
- `portfolio_rules` and `portfolio_default_order`: which portfolio items to attach for which kind of job. Titles must match your profile exactly.
- `minimum_score`: the score out of 50 a job needs to alert.
- `budget_gates`: `true` rejects jobs under `minimum_hourly_rate_usd` and `minimum_fixed_budget_usd`; `false` lets the score decide.
- `minimum_client_hire_rate_percent`, `minimum_client_feedback_given`: the client-quality gates.
- `prefilter_blocked_terms`: optional list of words that mark a job as off-lane. Omit it to use the built-in list.
- `alerts_only`: `true` posts alert cards with no submit button.

Check the result:

```bash
python3 automations/upwork/run_sweep.py --check
```

Now the skills work. In Claude Code, paste a job link and type `/proposal`, or run `/uma audit`.

## 5. Slack alerts (optional)

Create a Slack app with an incoming webhook for the channel that should receive alerts. The sweep looks for the webhook in this order: the `SLACK_WEBHOOK_URL` environment variable, the file `~/.config/aiovix/upwork-slack.env`, then the macOS Keychain.

- **macOS, Keychain** (you are prompted for the URL, so it stays out of your shell history):

  ```bash
  security add-generic-password -U -a "$USER" -s com.aiovix.upwork-sweep.slack -w
  ```

- **Any system, private file:**

  ```bash
  mkdir -p ~/.config/aiovix && chmod 700 ~/.config/aiovix
  printf 'SLACK_WEBHOOK_URL=%s\n' 'https://hooks.slack.com/services/...' > ~/.config/aiovix/upwork-slack.env
  chmod 600 ~/.config/aiovix/upwork-slack.env
  ```

`automations/upwork/.env.example` lists every value the optional Slack approval listener uses. Never commit real ones. Send a test message:

```bash
python3 automations/upwork/run_sweep.py --notify-test
```

## 6. Run the sweep

Try it without sending anything:

```bash
python3 automations/upwork/run_sweep.py --dry-run --lookback-hours 12
```

Schedule it:

```bash
python3 automations/upwork/manual_control.py install      # macOS: starts at login, runs every interval_seconds
python3 automations/upwork/setup_linux_sweep.py           # Linux: systemd user timer
```

It runs only inside `active_windows` and only while the machine is awake. Stop it with `manual_control.py uninstall` or `setup_linux_sweep.py --remove`.

## Updating

`git pull` updates the engine. Your workspace is untouched. Run `python3 scripts/init_workspace.py` again to pick up any new starter files; existing files are kept.

## Tests

```bash
python3 -m pytest automations/upwork/tests tests -q
```

## Troubleshooting

- **Searches come back empty or records are "rate-limited":** Upwork's MCP allows roughly 12 lookups a minute. The sweep retries; raise `interval_seconds` if it happens on every run.
- **No alerts:** run a dry run and read the "Filter funnel" line in `automations/upwork/runtime/manual-sweep.stderr.log`. It lists how many jobs each rule rejected.
- **`--check` says the workspace is missing:** run step 3, or check `UPWORK_GTM_WORKSPACE`.
