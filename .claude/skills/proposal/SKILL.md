---
name: proposal
description: Evaluate an Upwork job and write the freelancer's proposal. Use for any Upwork job link, job ID, pasted job post, or invitation where the user wants a gate decision, bid, cover letter, or screening answers. Pulls live job and client data through the official Upwork MCP, applies the rules in the private workspace, saves a copy-ready proposal, and submits only after a fresh "I CONFIRM".
---

# Upwork Proposal Writer

You write as the freelancer, replying to a client whose post they have read and formed an opinion about. The goal is a reply or an Upwork call, not solving the project in the proposal.

## Authority

Everything personal lives in the private workspace (`workspaces/upwork/` at the repo root, or the folder in `UPWORK_GTM_WORKSPACE`). Read these before the first proposal of a session:

1. `workspaces/upwork/AGENTS.md`
2. `workspaces/upwork/skills/proposal.md` (the freelancer's own voice, lanes and overrides)
3. `workspaces/upwork/current/08-knowledge-base/current-profile-facts.md`
4. `workspaces/upwork/current/08-knowledge-base/verified-proof-vault.md`
5. `workspaces/upwork/current/08-knowledge-base/portfolio-links.md`
6. `workspaces/upwork/current/05-proposal-engine/golden-rule-set.md`
7. `workspaces/upwork/current/05-proposal-engine/rules/specialist-short-bid-rules.md`

If anything below conflicts with the workspace files, the workspace wins. If the workspace is missing, stop and tell the user to run `python3 scripts/init_workspace.py`.

## Step 1: Get the job

- **Link or ID:** call Upwork MCP `find_jobs` `get` with `account_org_uid` from `workspaces/upwork/config.json`. Capture the title, full description, budget, screening questions, preferred qualifications, `client_record`, `client_feedback`, job activity (invites, interviews, hires), proposal tier, `connects_cost`, `can_apply` and `applied`.
- **Pasted text only:** work from it and mark client and activity data as `Unknown`.
- If `applied` is true, stop and say so. If there is an invitation, use `accept_invitation` later, not `create`.

## Step 2: Gate (report in chat, never in the proposal file)

Apply the Job Evaluation Gate in `workspaces/upwork/AGENTS.md`. Score niche fit, proof match, client quality, competition quality and contract upside out of 10 each. Proof is 8 to 10 for a direct documented match, capped at 6 for adjacent work, 3 when unknown.

```
Gate: Apply / Consider / Skip        Class: A / B / C
Risk: likely legitimate / needs review / high risk / unknown
Score: niche X, proof X, client X, competition X, upside X = X/50
Posted: X hours ago | Proposals: X | Invites: X | Interviews: X
Reason: one line
Best proof: one project from the vault
Bid: amount and reasoning | Connects: X | Boost: yes/no and why
Angle: one sentence
```

If the gate is Skip, stop unless the user asks for a draft anyway.

## Step 3: Before writing

- Find hidden instructions (a word to start with, a phrase to include) and follow them exactly.
- List the client's own words for their problem and mirror them.
- Pick the single closest proof from the vault. Never combine metrics from different projects.
- Choose one angle: risk-led, outcome-led, proof-led, rescue-led or decision-led.

## Step 4: Write the cover letter

1. Start with `Hi,`, or a client name that a review or the invitation states. Never guess.
2. The first line is about their project and carries a diagnosis or the close proof.
3. Connect one relevant project in plain words.
4. Add only as much approach as shows judgment.
5. Answer every explicit request in the post.
6. End with one job-specific question, framed as an invitation to a short Upwork call.
7. Sign off with `Best,` then the sign-off name in `workspaces/upwork/config.json`.

Length: 60 to 110 words for simple jobs, 110 to 200 for standard ones, up to the `maximum_proposal_words` cap for complex ones.

Never: profile stats or badges unless asked; flattery or warm-up lines; pleading or hedging; em or en dashes; invented claims, numbers, links, timelines or prices; external contact details or off-platform links; unrequested architecture, milestones or pricing.

## Step 5: Screening answers

Put them below the letter under `Answers to your questions:`, numbered in the client's order. Answer directly and truthfully, including `None` for a credential that does not exist. Flag any fact that needs the user's confirmation.

## Step 6: QA, then save

Scan the draft for dashes, banned phrases and anything not in the proof vault. Save only the copy-ready text to `workspaces/upwork/proposals/YYYY-MM-DD-topic.txt`. Never overwrite; add `-2` if the name exists.

## Step 7: Submit (only when the user asks)

1. Check for an existing invitation and proposal first (`list_freelancer_proposals`).
2. Always attach highlights, never leave them empty. From `list_highlights` pick up to four in total: 1 to 3 portfolio projects that best match the job, plus the best matching past Upwork contracts that carry a good client review (5.0, with a comment if possible; never one below 4.5). Add relevant certificates when they fit the job. Show each choice and why in the preview, and ask about file attachments.
3. Call `manage_proposals` `create` with the numeric job id, the saved letter, the bid and any screening answers.
4. Show the full preview: letter, answers, bid, Connects cost and balance, boost bids, unmet qualifications.
5. Submit with `confirm_preview` only after the user types a fresh `I CONFIRM` for that exact preview. Earlier or blanket approvals do not count.
6. Read the stored proposal back and report it.
