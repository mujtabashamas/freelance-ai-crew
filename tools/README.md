# Manual Upwork research program

`program.py` is an offline measurement tool. It makes **no Upwork or Slack calls**, submits no proposals, and schedules nothing. Enter only counts from your own manual searches, personal proposal outcomes, and Upwork Stats. Its default data file is `automations/upwork/runtime/research-program.json`, which is git-ignored; do not put client descriptions, credentials, or private messages in IDs.

From the repository root:

```bash
python3 tools/program.py searches
python3 tools/program.py record-search --date 2026-09-25 --lane rescue --results 12 --relevant 4 --viable 1
python3 tools/program.py record-proposal --id local-001 --date 2026-09-25 --lane rescue --variant outcome-led --connects 20
python3 tools/program.py record-outcome --id local-001 --viewed yes --replied no
python3 tools/program.py record-profile --date 2026-09-25 --version baseline --views 4 --invites 1
python3 tools/program.py report --month 2026-09
```

The numbers above are syntax examples, **not account observations**. Never enter them as results unless they actually occurred. Omit any unknown profile field; proposal outcomes begin as `unknown`, not `no`. Use `--boost-connects` on a proposal to record the maximum boost bid, not a settled refund/charge. The report shows search yield, personal views/replies/interviews/hires, opening variants, Connects committed, and outstanding outcome checks. It does not infer causal lift from tiny samples.

## Operating cadence

1. Enable [Upwork's native instant job alerts](https://support.upwork.com/hc/en-us/articles/36001273797907-How-to-get-instant-job-alerts) if the account has Freelancer Plus and eligible proposal history. Set mobile/email preferences inside Upwork. This is a user action; the local program cannot configure it.
2. When you choose to search, use `searches` to copy the four buyer-language hypotheses into Upwork's normal search UI. An hourly *manual* check is fine if useful; this program does not poll Upwork. Review the complete brief and current account rules before any application.
3. Record aggregate results after each search: `results` seen, `relevant` to delivery, and `viable` after client/economics review. Repeated checks can include the same jobs; do not call the sums unique opportunities.
4. Record each proposal only after you submit it yourself. At 48 hours and seven days, update its personal outcomes from Upwork Stats or the proposal page. `unknown` is not a failed result.
5. Capture profile Stats before and after a single approved title/overview test. Compare matched time windows and don't attribute all invite changes to copy alone.
6. Review the report weekly. Spend the 1,500-Connect ceiling only against the separate October plan and actual account ledger. This tracker is not a spend-authority or application engine.

The old scheduled MCP sweep remains paused. Upwork's [MCP guidance](https://support.upwork.com/hc/en-us/articles/55446516654611-How-to-use-Upwork-with-AI-agents-through-MCP) directs users to seek clarification on scheduled activity, AI scoring/filtering, and storing MCP output; reducing the sweep to one hour does not itself grant approval.
