# Upwork Workspace Rules

This folder is the private source of truth for [YOUR NAME]'s Upwork job screening, proposals, profile facts, proof and tracking. It is ignored by the engine repository's git. Edit every `[BRACKETED]` value before the first sweep.

## Start Here

Read these files before producing Upwork work:

1. `current/08-knowledge-base/current-profile-facts.md`
2. `current/05-proposal-engine/golden-rule-set.md`
3. `current/05-proposal-engine/rules/specialist-short-bid-rules.md`
4. `current/08-knowledge-base/verified-proof-vault.md`
5. `current/08-knowledge-base/portfolio-links.md`
6. `current/07-tracking/saved-searches-v1.md` when finding or screening jobs

## Current Authority

Copy these from the live Upwork profile and keep them current. The platform header always overrides older drafts.

- Badge: [TOP RATED / RISING TALENT / NONE]
- Public title: `[YOUR PROFILE TITLE]`
- Public rate: $[RATE]/hr
- Job Success: [SCORE]%
- Availability: [HOURS PER WEEK]

## Positioning

[One paragraph: what you sell, who buys it, and the one edge that separates you inside that lane.]

Write with quiet authority. Never plead, apologize, hedge, or justify rate, location, background or fit. Authority comes from understanding the client's situation, making a useful observation, and connecting one relevant piece of work. Never advertise badges, earnings, Job Success, job count or hours inside a normal cover letter; use them only when a screening question asks.

## Job Evaluation Gate

Before drafting, report `Apply`, `Consider`, or `Skip` and evaluate:

1. Reject explicit location requirements that exclude [YOUR COUNTRY]. When Upwork says `can_apply=true` but omits location preferences, label that uncertainty and check again before preview.
2. Skills, seniority, domain, schedule and engagement inform fit and proof scoring. They are not automatic rejection gates.
3. Read activity against the client's hiring record. A proven hirer has five or more posts and an Upwork hire rate of 40% or higher: for that client, invites, interviews and a proposal count above 50 are scoring inputs, not gates. A client with five or more posts and a hire rate under 40% is Skip. A client with fewer than five posts is judged as new: Apply needs 50 or fewer proposals and zero known interviews. When the record is unknown, Apply needs 50 or fewer proposals, zero invites and zero interviews.
4. Grade client quality on payment verification, jobs with hires, credible spend, feedback given and repeat behaviour. Use `jobs_with_hires` from the job record; never compute hire rate as hires divided by posts.
5. Skip a client whose closed contracts show an average feedback score given to freelancers under 4.5.

Missing activity is `Unknown`, not a pass. Hard skips are limited to location ineligibility, prohibited or dishonest requests, unverified payment, excluded client countries, and strong evidence of poor client behaviour.

Score serious jobs out of 10 each for niche fit, proof match, client quality, competition quality and contract upside. Apply starts at 30/50.

## Proposal Rules

- Goal: earn a reply or an Upwork call, not solve the project in the proposal.
- Start with `Hi,` or a client name that a review or invitation states. Never guess a name.
- The first visible lines carry a useful diagnosis or the closest proof. No "I read your post", biography or profile stats.
- Length: 60 to 110 words for simple jobs, 110 to 200 for standard technical jobs, up to 250 for complex ones.
- One relevant proof point by default, taken only from the proof vault.
- Mirror the client's vocabulary and answer every explicit question separately.
- End with one job-specific question, framed as an invitation to a short Upwork call.
- Close with `Best,` then `[YOUR FIRST NAME]`.
- Never invent a claim, link, client name, metric, availability, price or timeline.
- No external contact details or off-platform meeting links.
- No em dashes or en dashes. No filler phrases such as `perfect fit`, `I believe`, `cutting-edge`.

## Pricing

- Bid below the client's stated ceiling. For fixed work, 10 to 17% under the stated budget.
- Public rate $[RATE]/hr; never bid below $[FLOOR]/hr.
- Boost only on a proven hirer's job that is under an hour old, and keep the bid small.

## Output Handling

Save only copy-ready proposals in `proposals/YYYY-MM-DD-topic.txt`. Never overwrite an existing proposal. Put screening answers below the letter under `Answers to your questions:`.

## Rules That Do Not Bend

Scheduled work is read-only. No scraping, no auto-apply, no browser automation of the account, no fake jobs, no feedback manipulation. A proposal is submitted through Upwork's official MCP only after a full preview and a fresh, interactive `I CONFIRM` for that exact proposal. Blanket approvals never count.
