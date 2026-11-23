# Upwork Saved Search System

Purpose: find high-fit jobs quickly, reject weak opportunities before spending connects, and keep the daily review manageable.

Upwork supports uppercase `AND`, `OR`, and `NOT`, parentheses, quoted phrases, and `*` wildcards. Save the searches below after applying the listed filters. Do not automate applications, messages, or account activity.

## Search Rules

- Sort every feed by `Newest`.
- Reject explicit location requirements that exclude [YOUR COUNTRY]; treat missing preference data as unverified even when Upwork says `can_apply=true`.
- Include `Expert` and relevant `Intermediate` jobs. Seniority informs scoring rather than acting as a rejection gate.
- Prefer `Less than 5` and `5 to 10` proposals.
- Require payment verification before starting work. A verified new client with a serious brief can enter Review even when history is limited.
- Saved searches discover jobs. They cannot replace the full client, activity, and history evaluation.
- Keep the eight focused lanes plus the Healthcare AI Radar active. The automation uses each lane's `MCP searches` block; the boolean `Query` blocks are for manual website searches only.
- Search by stack and buyer vocabulary, not only broad job titles. Useful terms include Twilio, Vapi, Retell, ElevenLabs, HubSpot, WhatsApp, RAG, Pinecone, vector DB, OCR, Stripe, OpenAI tools/function calling, appointment booking, and CRM automation.
- The lane prices below are targeting references for full scopes, not hard search filters.
  Consider credible bounded audits, fixes, and integrations from about $250 fixed or $20/hour;
  judge the deliverable, client, Connect cost, and expansion potential together.
- During MCP sweeps, fetch additional pages until the oldest result crosses the previous completed-sweep timestamp or no next page remains. Reviewing only the first ten results is not a complete sweep.
- Preserve the complete saved query, including exclusion terms, when calling the MCP. Do not silently shorten it into a noisier search.

## Review Priority

These nine lanes are an example set for a full-stack AI developer. Replace them with your own: keep the two-digit headings and the `MCP searches` block in each lane, because the sweep reads those. Order the lanes by where your proof is strongest.

Skill-tag searches (`skills:`) only work for exact Upwork skill names, and work best for tags that are on your own profile.

Off-lane terms are filtered twice: the `exclude:` line in each lane drops titles, and `prefilter_blocked_terms` in `config.json` drops rows whose title, snippet or tags contain a blocked term.

## How the Automation Searches

Testing on 2026-09-29 showed that the Upwork MCP `query` parameter does not honor `AND`, `OR`, or `NOT`. It runs a loose semantic match: the old boolean lanes returned 188 results with only 120 unique jobs, many of them off-topic, and the voice lane returned zero. Each lane now gives the automation an `MCP searches` block of precise searches:

- `title: words` matches jobs whose title contains every word (stemmed).
- `skills: Skill Name` matches jobs tagged with that exact Upwork skill.
- `exclude: term, term` drops results whose title contains any listed term, applied locally after the search.
- `experience: expert` optionally limits the searches in that lane to Expert jobs.

Every search sorts by newest and requires payment verification. The `Query` block remains for manual searches on the Upwork website, where boolean operators work.

In the same test window, the new lanes found 152 unique recent jobs, 60 with a qualifying budget, against 120 and 47 for the boolean lanes.

## 01 - AI Agents and Agentic Systems

**Query**

```text
("AI agent" OR "agentic AI" OR "multi-agent" OR LangGraph OR "tool calling" OR MCP) AND (Python OR TypeScript OR Claude OR OpenAI) NOT (tutor OR course OR internship OR "data entry")
```

**MCP searches**

```text
title: AI agent
skills: AI Agent Development
skills: Agentic Workflows
exclude: cold caller, appointment setter, sales rep, commission, real estate agent, tutor, course, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** production agents, tool execution, state, evaluation, guardrails, approval gates, MCP servers, and agent-to-system integrations.

**Best proof:** [your closest verified project for this lane].

## 02 - AI Automation Built in Code

**Query**

```text
("AI automation" OR "workflow automation" OR "business process automation") AND (API OR webhook OR CRM OR agent OR Python) NOT (n8n OR Zapier OR "Make.com" OR GoHighLevel OR "data entry" OR tutor OR course OR "video editor")
```

**MCP searches**

```text
title: AI automation
title: workflow automation
skills: AI Automation
exclude: video editor, youtube, data entry, tutor, course, virtual assistant, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** operational workflows built in code (Python, FastAPI, TypeScript): agents that take actions, API orchestration, approvals, reporting, and internal tools. Skip posts that require n8n, Make, Zapier or GoHighLevel.

**Best proof:** [your closest verified project for this lane].

## 03 - CRM Automation

**Query**

```text
("CRM automation" OR "AI CRM" OR "custom CRM" OR "sales automation" OR "lead follow-up") AND (AI OR API OR workflow OR integration) NOT (WordPress OR "snapshot" OR "cold caller" OR "data entry")
```

**MCP searches**

```text
title: CRM
skills: CRM Automation
exclude: snapshot, cold caller, data entry, virtual assistant, wordpress, appointment setter, hubspot admin, salesforce admin, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** lead capture, scoring, routing, follow-ups, call logging, pipeline automation, and custom or AI-assisted CRMs. `CRM Automation` was on 145 job posts a week in the demand sweep.

**Best proof:** [your closest verified project for this lane].

## 04 - RAG and Document Search

**Query**

```text
(RAG OR "retrieval augmented generation" OR "document AI" OR OCR OR "document processing") AND (LLM OR OpenAI OR Claude OR extraction OR citations) NOT (academic OR thesis OR tutor OR course)
```

**MCP searches**

```text
title: RAG
title: document AI
skills: Retrieval Augmented Generation
skills: LangChain
exclude: tutor, course, thesis, academic, data entry, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** document ingestion, structured extraction, source-grounded search, citations, review queues, and human approval.

**Best proof:** [your closest verified project for this lane].

## 05 - Claude, OpenAI and LLM Integration

**Query**

```text
(Claude OR "Claude Code" OR "Anthropic" OR LLM OR "OpenAI API") AND (integration OR agent OR automation OR API OR app) NOT (tutor OR course OR "prompt writer" OR "content writer")
```

**MCP searches**

```text
title: Claude
title: LLM
skills: Claude
skills: OpenAI API
skills: AI Model Integration
exclude: tutor, course, training data, content writer, prompt writer, install, recording, designer, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** Claude and OpenAI integrations, LLM features inside existing systems, Claude Code or skills builds, and model-backed internal tools. `Claude` appeared in 66 job titles a week.

**Best proof:** [your closest verified project for this lane].

## 06 - AI Inside an Existing Product

**Query**

```text
("full stack AI" OR "AI integration" OR "AI feature" OR "existing app" OR "existing platform") AND (Next.js OR React OR FastAPI OR Python OR TypeScript) NOT (WordPress OR Webflow OR Wix OR Shopify OR MVP OR internship)
```

**MCP searches**

```text
title: full stack AI
title: AI integration
title: AI feature
skills: AI App Development
skills: FastAPI
exclude: wordpress, webflow, wix, shopify, lovable, bubble, internship, designer, mvp, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** adding an agent, assistant or AI feature to a product that already exists, fixing or extending an AI feature, and hardening an AI prototype for production.

**Best proof:** [your closest verified project for this lane].

## 07 - Voice AI and Receptionists

**Query**

```text
("voice AI" OR "AI voice agent" OR "AI receptionist" OR Vapi OR Retell) AND (booking OR intake OR CRM OR calls OR Twilio) NOT (voiceover OR "voice actor" OR narration OR audiobook OR "cold caller")
```

**MCP searches**

```text
title: voice agent
title: voice AI
title: AI receptionist
skills: AI Voice Agent Development
exclude: voiceover, voice over, voice actor, narrator, narration, recording, speaker, dubbing, cold caller, sales rep, commission, closer, appointment setter, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** inbound or outbound voice agents, qualification, booking, intake, transcripts, summaries, CRM logging, and human handoff. Apply only when the job maps closely to your own proof.

**Best proof:** [your closest verified project for this lane].

## 08 - AI Developer and Engineer Roles

**Query**

```text
("AI developer" OR "AI engineer") AND (Python OR TypeScript OR Next.js OR FastAPI OR Claude OR OpenAI) NOT (intern OR internship OR junior OR tutor OR trainer)
```

**MCP searches**

```text
title: AI developer
title: AI engineer
exclude: internship, junior, tutor, trainer, training data, evaluation specialist, sales, lovable, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** ongoing or senior AI developer roles and long-term delivery partnerships. `AI developer` appeared in 207 job titles a week.

**Best proof:** [your closest verified project for this lane].

## 09 - Healthcare AI Radar

**Query**

```text
(healthcare OR medical OR clinic OR patient OR telehealth OR pharmacy OR EHR) AND (AI OR agent OR automation OR LLM OR voice) NOT (WordPress OR Shopify OR billing OR coder OR transcriptionist OR internship)
```

**MCP searches**

```text
title: healthcare AI
title: medical AI
title: patient intake
title: clinic automation
exclude: wordpress, shopify, wix, webflow, medical billing, medical coder, transcription, virtual assistant, scribe, writer, internship, junior, designer, n8n, zapier, make.com, gohighlevel, highlevel, ghl, trading, crypto, forex, blockchain, web3, scraping, scraper
```

**Use for:** healthcare builds in any lane: patient intake, clinic and practice workflows, staffing, pharmacy and wellness apps.

## Full Application Evaluation

Open the full job and classify it after these checks:

1. **Location:** explicit requirements allow [YOUR COUNTRY], or Upwork reports `can_apply=true` with preferences marked unverified.
2. **Qualification:** the work matches proven AI, full-stack, automation, RAG, voice, SaaS, CRM, API, or cloud delivery capability.
3. **Competition:** zero interviews and invites is ideal. One to three interviews or client invites remain viable when proof and upside are strong. Active hiring, many unanswered invites, or advanced interview activity lowers the score.
4. **Client quality:** use verified billing, `jobs_with_hires`, credible spend, average contract scale, feedback, and repeat behavior. Never derive hire rate from total hires divided by total posts.
5. **History and authenticity:** prior jobs, billings, freelancer feedback, review language, and hiring behavior form a believable pattern.

Unknown data is a risk factor, not an automatic rejection. A verified new client with a serious brief can enter Review, while multiple inconsistencies remain a reason to skip.

Additional Connect protection:

- Jobs with 20 to 50 proposals remain viable for A-class and differentiated B-class opportunities.
- Jobs with 50+ proposals and zero interviews are skipped by default.
- Client accounts under 7 days old with unverified payment are high risk.

Hard skips are reserved for:

- location ineligibility
- prohibited, dishonest, or off-platform requests
- strong evidence of poor client behavior

## Client and History Risk Signals

Reject or escalate for manual review when several signals appear together:

- High hire rate produced mainly by very small or unrelated contracts.
- Repeated identical jobs, repeated cancellations, or many posts without hires.
- Generic five-star feedback repeated word-for-word across different freelancers.
- Prior billings do not support the scale claimed in the new project.
- Large scope paired with a history of only low-value hires and compressed timelines.
- Client location, company description, job language, and previous hiring pattern materially conflict.
- Reviews mention scope changes, nonpayment, account holds, abusive communication, or unresolved disputes.
- A prior freelancer history appears manufactured through clusters of tiny contracts, reciprocal-looking reviews, or implausibly broad work completed at the same time.
- Client account is less than 7 days old and payment is unverified.

One weak signal is not proof of fraud. Multiple inconsistencies mean do not apply without a deliberate review.

## A/B/C Attack And Scoring

After the full gate, classify serious jobs:

| Class | Definition | Action |
|---|---|---|
| A | Uncanny fit + strong client + high upside + relevant proof | Customize heavily and consider boost |
| B | Good fit but less differentiated | Normal bid or small boost |
| C | Can do it, but many others can too | Skip |

Score serious jobs:

| Dimension | Score |
|---|---:|
| Niche fit | /10 |
| Proof match | /10 |
| Client quality | /10 |
| Competition quality | /10 |
| Contract upside | /10 |

Rule of thumb:

- 40-50: A-class
- 32-39: apply if fresh, credible, and supported by proof
- 30-31: Review only with a concrete reason to revisit
- below 30: skip

Track viewed rate, interview rate, hire rate, Connects per interview, Connects per hire, revenue per Connect, and boosted vs non-boosted performance.

## Daily Search Routine

Run two short reviews instead of monitoring continuously:

### MCP Manual Command

Use `Run Upwork sweep` as the standard manual trigger. It does not run in the background and does not submit proposals.

For each sweep:

1. Check the freelancer dashboard for invitations, offers, unread messages, contract updates, matching jobs, and Connects.
2. Run the eight focused searches and the Healthcare AI Radar in recency order using each complete saved query.
3. Paginate each feed until its oldest result crosses the previous sweep timestamp or no next page remains, then keep only jobs posted since the previous recorded sweep.
4. Deduplicate jobs found by more than one search.
5. Fetch full job and client details for relevant candidates, including activity, invites, interviews, client record, recent work history, qualifications, and Connect cost.
6. Apply the full evaluation and A/B/C scoring.
7. Return no more than five jobs, ranked as `Apply now`, `Consider`, or `Skip`.
8. For each surviving job, show the job link, age, budget/rate, proposal count, client quality, Connect cost, closest proof, score, and one-line reason.

### Current Shortlist Filters

- Exclude clients in the countries listed in `excluded_client_countries` from the recommended sweep shortlist.
- Prefer a demonstrated hiring record, but do not require one when a
  payment-verified client has separate open or recent postings for relevant AI,
  SaaS, automation, or full-stack work.
- Use `jobs_with_hires`, feedback, recent contracts, and related posting history
  to assess buying intent. Total spend is context, not a hard threshold.
- For a zero-hire client, record the related postings that support credibility.
  The current job alone is insufficient evidence.
- Keep new clients without corroborating posting history out of the shortlist
  unless the freelancer explicitly asks to review speculative opportunities.
- If no job passes these commercial filters, report zero qualified jobs instead of presenting technically relevant weak accounts.
10. Draft only when the freelancer asks for a named job. Proposal approval and submission remain manual.

Record the sweep timestamp after completion so the next manual check can focus on newer postings. If no job passes, say so directly instead of lowering the gate.

Useful follow-up commands:

- `Draft proposal for #2` - apply the full proposal rules and save copy-ready text without submitting it.
- `Deep-check #1` - inspect the job, client history, competition, qualifications, and closest proof again.
- `Check my Upwork dashboard` - review invitations, offers, unread messages, contracts, matching jobs, and Connects without running all searches.
- `Check proposal performance` - inspect recent submitted proposals and available client-activity insights.
- `Show saved Upwork jobs` - list bookmarked jobs for a decision session.

### Session A - Fresh Jobs

- Open the eight focused feeds, then the Healthcare AI Radar, all sorted by newest.
- Review only jobs posted since the previous session.
- Score relevant jobs using the full evaluation.
- Save a maximum of five jobs for deeper analysis.
- Do not spend Connects on a Review job. Apply needs at least 32/50 and complete evidence;
  prioritize the highest-proof opportunities even when other jobs clear the threshold.

### Session B - Decisions

- Apply the full graded evaluation to saved jobs.
- Rank surviving jobs by proof match, client quality, scope value, and freshness.
- Draft only for the strongest opportunities.
- Record the search name and rejection reason in the experiment tracker.

## Search Maintenance

- Review performance after every 20 opened jobs per search.
- Keep a search when at least 20% of opened jobs reach the full scoring stage.
- Tighten exclusions when the same irrelevant category appears three times.
- Do not add a new saved search unless it finds a distinct buyer intent not covered above.
- Rename searches using the numeric labels above so tracking remains consistent.
- Upwork allows up to 30 saved searches, but this system intentionally uses nine to prevent duplication and review fatigue.
