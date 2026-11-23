# Upwork Golden Rule Set

Status: quick gate. `AGENTS.md` holds the full rules; the numbers below must match `config.json`.

1. Review every saved-search lane in `current/07-tracking/saved-searches-v1.md`.
2. Reject explicit location requirements that exclude [YOUR COUNTRY]; mark missing preferences unverified when Upwork says `can_apply=true`. Exclude clients in the countries listed in `excluded_client_countries`.
3. Payment must be verified.
4. Read activity against the client's hiring record. A proven hirer has five or more posts and a hire rate of 40% or higher: invites, interviews and a count above 50 proposals are scoring inputs for that client, not gates. Five or more posts with a hire rate under 40% is Skip. Fewer than five posts is a new client: Apply needs 50 or fewer proposals and zero known interviews.
5. Prior hires and direct proof raise the score but are not required. A payment-verified new buyer can qualify with a serious, specific brief.
6. Skip a client who rates freelancers low (average feedback given under 4.5), and reject suspicious client patterns even when payment and spend look fine.
7. Skills, domain, schedule, seniority and proof affect scoring, not automatic rejection.
8. Recommend a bid below the client's stated ceiling; for fixed work, 10 to 17% under the stated budget. Never price a full build as a small task.
9. Apply requires at least the `minimum_score` in `config.json` (out of 50) and every ready-state gate.
10. Answer every application question separately. Never invent claims, numbers, prices, timelines or links.
11. Alerts go out only for submission-ready Apply jobs.
12. Unattended submission is prohibited. The official Upwork MCP may submit one proposal only after a full preview and a fresh, interactive `I CONFIRM` for that exact preview.
13. Human judgment overrides the score. If a client looks fake or commercially wrong, skip it.
