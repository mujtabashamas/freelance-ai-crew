#!/usr/bin/env python3
"""Run a read-only Claude/Upwork sweep and notify Slack of new qualified jobs."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo


try:
    from .workspace import CONFIG_PATH, WORKSPACE, load_profile
except ImportError:  # Direct execution from this directory.
    from workspace import CONFIG_PATH, WORKSPACE, load_profile

AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
ROOT = WORKSPACE
PROFILE = load_profile()
# Optional `relevance_terms` in the workspace config replaces the built-in list below.
RELEVANCE_TERMS = tuple(str(term).casefold() for term in PROFILE.get("relevance_terms") or ())
HOME_COUNTRY = PROFILE["country"]
SIGN_OFF = "Best,\n" + PROFILE["sign_off_name"]
# Countries a remote freelancer in HOME_COUNTRY can apply to when a job requires a location.
ELIGIBLE_LOCATIONS = {HOME_COUNTRY.casefold(), "worldwide", "global"} - {""}
RUNTIME_DIR = AUTOMATION_DIR / "runtime"
PROMPT_PATH = AUTOMATION_DIR / "sweep-prompt.md"
SAVED_SEARCHES_PATH = ROOT / "current/07-tracking/saved-searches-v1.md"
SCHEMA_PATH = AUTOMATION_DIR / "sweep-output.schema.json"
UPWORK_CLIENT_PATH = AUTOMATION_DIR / "upwork_read_client.mjs"
STATE_PATH = RUNTIME_DIR / "state.json"
REPORTS_DIR = RUNTIME_DIR / "reports"
LOCK_PATH = RUNTIME_DIR / "sweep.lock"
KEYCHAIN_SERVICE = "com.aiovix.upwork-sweep.slack"
SLACK_BOT_TOKEN_SERVICE = "com.aiovix.upwork-slack.bot-token"
SLACK_CHANNEL_ID_SERVICE = "com.aiovix.upwork-slack.channel-id"
LINUX_SLACK_ENV_PATH = Path.home() / ".config/aiovix/upwork-slack.env"


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def isoformat(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default.copy()
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
        temp_path = Path(handle.name)
    temp_path.replace(path)


def parse_timestamp(value: str | None, fallback: dt.datetime) -> dt.datetime:
    if not value:
        return fallback
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        return fallback


def calculate_cutoff(config: dict, state: dict, now: dt.datetime) -> dt.datetime:
    maximum_lookback = dt.timedelta(seconds=int(config["maximum_lookback_seconds"]))
    earliest = now - maximum_lookback
    previous = parse_timestamp(state.get("last_completed_at"), earliest)
    return max(previous, earliest)


# Rule files the evaluator must follow. They are pasted into the prompt so the model does not
# spend several tool turns reading them on every run.
RULE_FILES = (
    "AGENTS.md",
    "current/08-knowledge-base/current-profile-facts.md",
    "current/08-knowledge-base/verified-proof-vault.md",
    "current/08-knowledge-base/portfolio-links.md",
    "current/05-proposal-engine/golden-rule-set.md",
    "current/05-proposal-engine/rules/specialist-short-bid-rules.md",
    "skills/proposal.md",
    "skills/proposal-examples.md",
)


BUDGET_GATES_OFF_NOTE = (
    "- Budget gates are OFF (owner decision, 2026-11-23). A missing, low or placeholder budget "
    "never holds a job and never sends it to Review. Ignore every instruction below, and in the "
    "rule files, that makes a posted hourly or fixed minimum an Apply gate. Budget counts only "
    "inside the contract-upside score. The hourly and fixed figures above are bid guidance: when "
    "a posted hourly ceiling is under the hourly figure, recommend the top of the client's range "
    "and say in pricing_rationale that it is under his usual floor."
)


LANE_RULES_PATH = ROOT / "sweep-lanes.md"
DEFAULT_LANE_RULES = (
    "Lane discipline: favor the lanes listed in the saved searches and the work the profile "
    "facts and proof vault can back up. Score niche fit at 5/10 or lower for a job outside "
    "those lanes unless close proof exists."
)


def lane_rules_text() -> str:
    """The freelancer's own lane rules for the evaluator, from `sweep-lanes.md` in the workspace."""
    try:
        text = LANE_RULES_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    return text or DEFAULT_LANE_RULES


def rule_files_text() -> str:
    parts = []
    for relative in RULE_FILES:
        path = (ROOT / relative).resolve()
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            body = "(file missing: read it with the Read tool if it exists elsewhere)"
        parts.append(f"### File: {relative}\n\n{body.strip()}\n")
    return "\n".join(parts)


def render_prompt(config: dict, cutoff: dt.datetime, now: dt.datetime, snapshot: dict) -> str:
    replacements = {
        "{{RULE_FILES}}": rule_files_text(),
        "{{MAX_PROPOSALS}}": str(config.get("prefilter_max_proposals", 50)),
        "{{ACCOUNT_ORG_UID}}": str(config["account_org_uid"]),
        "{{CUTOFF}}": isoformat(cutoff),
        "{{NOW}}": isoformat(now),
        "{{MAX_ALERTS}}": str(config["maximum_alerts_per_run"]),
        "{{MAX_REVIEW_ALERTS}}": str(config["maximum_review_alerts_per_run"]),
        "{{MIN_SCORE}}": str(config["minimum_score"]),
        "{{MIN_REVIEW_SCORE}}": str(config["minimum_review_score"]),
        "{{MAX_CLIENT_INVITES}}": str(config["maximum_client_invites"]),
        "{{TARGET_HOURLY_RATE}}": str(config["target_hourly_rate_usd"]),
        "{{MIN_HOURLY_RATE}}": str(config["minimum_hourly_rate_usd"]),
        "{{MIN_FIXED_BUDGET}}": str(config["minimum_fixed_budget_usd"]),
        "{{LANE_RULES}}": lane_rules_text(),
        "{{FREELANCER_NAME}}": PROFILE["full_name"],
        "{{FREELANCER_FIRST_NAME}}": PROFILE["sign_off_name"],
        "{{FREELANCER_COUNTRY}}": HOME_COUNTRY or "the freelancer's country",
        "{{BUDGET_GATE_NOTE}}": "" if config.get("budget_gates", True) else BUDGET_GATES_OFF_NOTE,
        "{{EXCLUDED_COUNTRIES}}": ", ".join(config["excluded_client_countries"]),
        "{{SEARCH_SCOPE}}": str(config.get(
            "search_scope",
            "all nine approved saved searches, Upwork's personalized Most Recent feed, "
            "the newest-first Web/Software category feed, and the focused audit/integration/repair feed",
        )),
        "{{MARKETPLACE_SNAPSHOT}}": json.dumps(
            {key: value for key, value in snapshot.items() if key != "unfetched_rows"}, ensure_ascii=True),
    }
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    for key, value in replacements.items():
        prompt = prompt.replace(key, value)
    return prompt


def parse_mcp_searches(block: str) -> dict:
    """Parse a lane's `MCP searches` block into precise title/skill searches."""
    searches: list[dict] = []
    exclude: list[str] = []
    experience = None
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.casefold()
        if not value:
            continue
        if key == "title":
            searches.append({"title": value})
        elif key == "skills":
            searches.append({"skills": [skill.strip() for skill in value.split(",") if skill.strip()]})
        elif key == "exclude":
            exclude.extend(term.strip().casefold() for term in value.split(",") if term.strip())
        elif key == "experience":
            experience = value.casefold()
    if experience:
        searches = [{**search, "experience_level": experience} for search in searches]
    return {"searches": searches, "exclude": exclude}


def saved_search_queries() -> list[dict]:
    content = SAVED_SEARCHES_PATH.read_text(encoding="utf-8")
    heading = re.compile(r"^## (0[1-9]) - ([^\n]+)$", re.MULTILINE)
    lanes = []
    for match in heading.finditer(content):
        next_heading = re.search(r"^## ", content[match.end():], re.MULTILINE)
        section = content[match.end(): match.end() + next_heading.start()] if next_heading else content[match.end():]
        query = re.search(r"^\*\*Query\*\*\s*\n\s*```text\s*\n(.*?)\n```", section, re.MULTILINE | re.DOTALL)
        if not query:
            continue
        lane = {"id": match.group(1), "name": match.group(2).strip(), "query": query.group(1).strip()}
        mcp = re.search(r"^\*\*MCP searches\*\*\s*\n\s*```text\s*\n(.*?)\n```", section, re.MULTILINE | re.DOTALL)
        if mcp:
            parsed = parse_mcp_searches(mcp.group(1))
            if parsed["searches"]:
                lane["mcp_searches"] = parsed["searches"]
                lane["exclude"] = parsed["exclude"]
        lanes.append(lane)
    return lanes


def excluded_by_lane(job: dict, terms: list[str]) -> bool:
    title = str(job.get("title", "")).casefold()
    return any(term in title for term in terms)


def parse_mcp_text(result: dict) -> dict:
    for item in result.get("content", []):
        if item.get("type") == "text":
            return json.loads(item["text"])
    raise RuntimeError("Upwork MCP returned no JSON text payload")


def run_upwork_batch(calls: list[dict], timeout: int = 600) -> list[dict]:
    request = {"action": "batch", "calls": calls}
    for attempt in range(2):
        result = subprocess.run(
            ["node", str(UPWORK_CLIENT_PATH)],
            cwd=ROOT,
            input=json.dumps(request),
            text=True,
            capture_output=True,
            env=evaluator_environment(),
            timeout=timeout,
            check=False,
        )
        if result.returncode == 0:
            payload = json.loads(result.stdout)
            return [parse_mcp_text(item) for item in payload.get("results", [])]
        transient = re.search(r"fetch failed|timed out|timeout|ECONNRESET|ECONNREFUSED|\b50[234]\b", result.stderr, re.I)
        if attempt == 0 and transient:
            logging.warning("Transient Upwork collector error; reconnecting once")
            time.sleep(2)
            continue
        raise RuntimeError(f"Upwork collector failed: {result.stderr.strip()[-2000:]}")
    raise RuntimeError("Upwork collector retry ended without a result")


def published_at(job: dict) -> dt.datetime | None:
    value = job.get("published_date") or job.get("created_date")
    if not value:
        return None
    fallback = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return parse_timestamp(value, fallback)


def relevant_to_delivery(job: dict) -> bool:
    text = " ".join(
        [
            str(job.get("title", "")),
            str(job.get("description_snippet", "")),
            " ".join(str(skill) for skill in job.get("skills", [])),
        ]
    ).casefold()
    terms = (
        "ai ", "artificial intelligence", "llm", "rag", "agent", "automation",
        "full stack", "full-stack", "saas", "next.js", "nextjs", "react",
        "node.js", "nodejs", "python", "fastapi", "api integration", "web application",
        "internal tool", "crm", "document processing", "ocr", "voice ai",
        "software architect", "technical lead", "supabase", "stripe", "security audit",
        "production readiness", "dashboard", "mvp", "webhook", "integration",
        "database", "bug fix", "typescript", "product rescue",
    )
    return any(term in text for term in RELEVANCE_TERMS or terms)


# Top-down rejection filters. Each stage is cheaper than the one after it, and a job leaves the
# sweep at the first stage that proves it cannot become an Apply. Stage 1 reads only the search
# row (no extra request). Stage 2 reads the live job record (one request, no model). Only jobs
# that pass both reach the evaluator.
DEFAULT_BLOCKED_TERMS = (
    "n8n", "zapier", "make.com", "gohighlevel", "go high level", "highlevel", "ghl",
    "trading bot", "trading", "crypto", "forex", "blockchain", "web3", "solana", "nft",
    "scraping", "scraper", "wordpress", "shopify", "webflow", "wix", "bubble.io",
    "data entry", "virtual assistant", "cold calling",
)


def dollar_amounts(value: object) -> list[float]:
    return [float(item.replace(",", "")) for item in re.findall(
        r"\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", str(value or "")
    )]


def proposals_floor(job: dict) -> int | None:
    """Lowest proposal count the row's tier allows: '50+' -> 51, '20 to 50' -> 20."""
    tier = str(job.get("proposals_tier") or "")
    numbers = [int(item) for item in re.findall(r"\d+", tier)]
    if not numbers:
        return None
    if "+" in tier:
        return numbers[0] + 1
    if "less" in tier.casefold():
        return 0
    return numbers[0]


def row_rejection(job: dict, config: dict) -> str | None:
    """Stage 1: reject from the search row alone. Returns the reason, or None to keep."""
    if job.get("applied") or job.get("is_applied"):
        return "already applied"
    client = job.get("client") or {}
    excluded = {country.casefold() for country in config.get("excluded_client_countries", [])}
    # Upwork sometimes returns a three-letter code in place of the country name.
    excluded.update(name[:3] for name in list(excluded))
    if str(client.get("country", "")).casefold() in excluded:
        return "excluded client country"
    verification = str(client.get("verification_status", "")).casefold()
    if verification and verification != "verified":
        return "payment not verified"
    amounts = dollar_amounts(job.get("budget"))
    job_type = str(job.get("job_type", "")).casefold()
    if amounts and config.get("budget_gates", True):
        if "hour" in job_type and max(amounts) < float(config.get("minimum_hourly_rate_usd", 20)):
            return "hourly ceiling below the floor"
        if "fixed" in job_type and max(amounts) < float(config.get("minimum_fixed_budget_usd", 500)):
            return "fixed budget below the minimum"
    elif not amounts and config.get("prefilter_require_budget", False):
        return "no posted budget"
    text = " ".join([
        str(job.get("title", "")),
        str(job.get("description_snippet", "")),
        " ".join(str(skill) for skill in job.get("skills", [])),
    ]).casefold()
    for term in config.get("prefilter_blocked_terms", DEFAULT_BLOCKED_TERMS):
        if re.search(r"(?<![a-z0-9])" + re.escape(str(term).casefold()) + r"(?![a-z0-9])", text):
            return f"off-lane: {term}"
    minimum_rating = config.get("prefilter_min_client_rating", 4.0)
    rating, reviews = client.get("rating"), int(client.get("total_reviews") or 0)
    if minimum_rating is not None and rating is not None and reviews >= 3 and float(rating) < float(minimum_rating):
        return "client rating below the minimum"
    if not relevant_to_delivery(job):
        return "not relevant to delivery"
    return None


def client_hiring_class(record: dict | None, config: dict) -> str:
    """'proven', 'low', 'new' or 'unknown', from Upwork's own hire rate on the full job record.

    The rate is read only when the client has enough posts that one hire cannot swing it
    (research report, 2026-11-18). With fewer posts the client is judged as new.
    """
    client = (record or {}).get("client_record")
    if not isinstance(client, dict) or client.get("jobs_posted") is None:
        return "unknown"
    if int(client["jobs_posted"]) < int(config.get("hire_rate_minimum_posts", 5)):
        return "new"
    rate = client.get("hire_rate_percent")
    if rate is None:
        return "unknown"
    return "proven" if float(rate) >= float(config.get("minimum_client_hire_rate_percent", 40)) else "low"


# Abbreviations are matched in upper case only, so "message us only on Upwork" is not a hit.
_REGION = (r"(?:US|U\.S\.|USA|UK|U\.K\.|EU|(?i:united states|north america|united kingdom|"
           r"europe|canada|australia|latin america|latam))")
_PEOPLE = r"(?i:applicants|candidates|freelancers|developers|engineers|contractors|talent)"
STATED_PREFERENCE_PATTERNS = (
    ("country", rf"\b{_REGION}(?i:[ -]based)?(?: {_PEOPLE})? (?i:only)\b"),
    ("country", rf"(?i:\b(?:must|need to|needs to|have to|has to) (?:be|live|reside) "
                rf"(?:based |located |physically )?in (?:the )?){_REGION}\b"),
    ("country", rf"(?i:\bonly (?:considering |accepting |hiring )?){_PEOPLE}"
                rf"(?i: (?:based |located |residing )?(?:in|from) (?:the )?){_REGION}\b"),
    ("agency", r"(?i:\b(?:agencies|agency) only\b|\bonly (?:hiring |considering |accepting )?agencies\b"
               r"|\bno (?:individual |solo )?freelancers\b)"),
)


def stated_preference(record: dict) -> str | None:
    """A country or agency restriction written into the description or the qualifications."""
    qualifications = record.get("preferred_qualifications") or {}
    contractor = str(qualifications.get("contractor_type") or "").casefold()
    if "agenc" in contractor and "individual" not in contractor and "independent" not in contractor:
        return "agency"
    posting = record.get("data", {}).get("marketplaceJobPosting", {})
    description = str((posting.get("content") or {}).get("description") or "")
    for kind, pattern in STATED_PREFERENCE_PATTERNS:
        if re.search(pattern, description):
            return kind
    return None


def client_feedback_given(record: dict | None) -> tuple[float, int] | None:
    """Average score this client gave freelancers on its closed contracts, and how many scores.

    Upwork returns a sample of the client's history, so this is a sample average, not a total.
    """
    closed = ((record or {}).get("client_work_history") or {}).get("closed") or []
    scores = [float(item["feedback_score"]) for item in closed
              if isinstance(item, dict) and item.get("feedback_score") is not None]
    if not scores:
        return None
    return sum(scores) / len(scores), len(scores)


def is_quick_job(row: dict | None, config: dict) -> bool:
    """A fixed-price post under the quick-job line: taken for a fast, clean review."""
    row = row or {}
    amounts = dollar_amounts(row.get("budget"))
    return bool(amounts and "fixed" in str(row.get("job_type", "")).casefold()
                and max(amounts) < float(config.get("quick_job_fixed_usd", 500)))


def record_rejection(record: dict, config: dict, row: dict | None = None) -> str | None:
    """Stage 2: reject from the live job record, before any model sees it.

    Activity is read against the client's hiring record. A proven hirer (five or more posts,
    hire rate at or above the minimum) may be interviewing, may have sent invites and may sit
    above the proposal cap. A client with the same history and a low hire rate is dropped.
    """
    if record.get("can_apply") is False:
        # Upwork also returns can_apply=false when the Connects balance is below the job's cost.
        # That is the owner's to fix, not a reason to hide the job, so only reject otherwise.
        cost, balance = record.get("connects_cost"), record.get("connects_balance")
        if cost is None or balance is None or float(balance) >= float(cost):
            return "Upwork says not eligible to apply"
    if record.get("applied") is True:
        return "already applied"
    preferred = record.get("preferred_locations")
    if isinstance(preferred, dict) and preferred.get("location_required"):
        countries = {str(country).casefold() for country in preferred.get("countries", [])}
        if countries and HOME_COUNTRY and not countries & ELIGIBLE_LOCATIONS:
            return f"required location excludes {HOME_COUNTRY}"
    hiring = client_hiring_class(record, config)
    if hiring == "low":
        return "client rarely hires"
    given = client_feedback_given(record)
    if (given and given[1] >= int(config.get("client_feedback_minimum_samples", 3))
            and given[0] < float(config.get("minimum_client_feedback_given", 4.5))):
        # The owner is rebuilding Job Success (2026-11-23): a client who rates freelancers low
        # is not worth the contract, whatever the budget.
        return "client leaves low feedback"
    preference = stated_preference(record)
    if preference:
        return f"states a preference: {preference}"
    if is_quick_job(row, config):
        # Small fixed jobs are taken for a fast review, so only from a client who hires, and
        # only while the pool is small. The proven-hirer exception to the cap does not apply.
        if hiring != "proven":
            return "small fixed job from an unproven client"
        floor = proposals_floor(row or {})
        if floor is not None and floor > int(config.get("quick_job_max_proposals", 20)):
            return "small fixed job is already crowded"
    posting = record.get("data", {}).get("marketplaceJobPosting", {})
    activity = posting.get("activityStat", {}).get("jobActivity", {}) or {}
    interviews = int(activity.get("totalInvitedToInterview") or 0)
    invites = int(activity.get("invitesSent") or 0)
    if int(activity.get("totalHired") or 0) > 0:
        return "client already hired"
    if interviews > 0 and hiring != "proven":
        return "unproven client is already interviewing"
    if hiring == "unknown" and invites > int(config.get("maximum_client_invites", 0)):
        return "client has sent invites"
    row = row or {}
    amounts = dollar_amounts(row.get("budget"))
    if (hiring == "proven" and invites == 1 and interviews == 0 and amounts
            and "fixed" in str(row.get("job_type", "")).casefold()
            and max(amounts) < float(config.get("invite_pattern_small_fixed_usd", 1000))):
        # One invite, no interviews, small fixed job, established client: they are bringing in
        # someone they already know.
        return "one invite on a small fixed job"
    maximum_proposals = config.get("prefilter_max_proposals", 50)
    floor = proposals_floor(row)
    if (maximum_proposals is not None and floor is not None and floor > int(maximum_proposals)
            and hiring != "proven"):
        return "over the proposal cap"
    return None


def all_search_definitions() -> list[dict[str, str]]:
    searches = saved_search_queries()
    searches.append(
        {
            "id": "10",
            "name": "Upwork Personalized Most Recent",
            "query": "",
            "kind": "smart_search",
        }
    )
    return searches


def record_fetched(record: dict | None) -> bool:
    """False for a rate-limited or failed lookup, which comes back without the posting."""
    return bool(((record or {}).get("data") or {}).get("marketplaceJobPosting", {}).get("id"))


def fetch_full_records(org_uid: str, rows: list[dict], config: dict) -> list[dict | None]:
    """One live record per row, retrying lookups Upwork rate-limited. None where it never came."""
    records: dict[str, dict] = {}
    pending = list(rows)
    rounds = 1 + int(config.get("record_fetch_retries", 3))
    chunk = int(config.get("record_fetch_chunk", 6))
    for attempt in range(rounds):
        if not pending:
            break
        if attempt:
            logging.info("Upwork rate-limited %d job records; retrying in %ss",
                         len(pending), config.get("record_retry_wait_seconds", 60))
            time.sleep(float(config.get("record_retry_wait_seconds", 60)))
        failed = []
        for start in range(0, len(pending), chunk):
            batch = pending[start : start + chunk]
            responses = run_upwork_batch([
                {
                    "name": "upwork__find_jobs",
                    "arguments": {"action": "get", "org_uid": org_uid, "params": {"id": str(job["id"])}},
                }
                for job in batch
            ])
            for job, record in zip(batch, responses, strict=True):
                if record_fetched(record):
                    records[str(job["id"])] = record
                else:
                    failed.append(job)
        pending = failed
    return [records.get(str(job["id"])) for job in rows]


def collect_marketplace_snapshot(
    config: dict,
    cutoff: dt.datetime,
    selected_searches: list[dict[str, str]] | None = None,
    carry_rows: list[dict] | None = None,
) -> dict:
    searches = list(selected_searches) if selected_searches is not None else all_search_definitions()
    expected = int(config["expected_searches_per_run"])
    if len(searches) != expected:
        raise RuntimeError(f"Expected {expected} saved searches, found {len(searches)}")

    org_uid = str(config["account_org_uid"])
    active = []
    for search in searches:
        if search.get("mcp_searches"):
            for precise in search["mcp_searches"]:
                active.append({
                    **search,
                    "kind": "precise",
                    "precise": precise,
                    "cursor": None,
                    "pages": 0,
                })
        else:
            active.append({**search, "cursor": None, "pages": 0})
    jobs_by_id: dict[str, dict] = {}
    lane_hits: dict[str, int] = {}
    search_errors: list[str] = []

    while active:
        calls = []
        for search in active:
            if search.get("kind") == "smart_search":
                action = "smart_search"
                params = {
                    "mode": "most_recent",
                    "from_date": isoformat(cutoff),
                    "verified_payment_only": True,
                    "limit": 10,
                }
            elif search.get("kind") == "precise":
                action = "search"
                params = {
                    **search["precise"],
                    "sort": "recency",
                    "verified_payment_only": True,
                    "limit": 10,
                }
            elif search.get("kind") == "category_search":
                action = "search"
                params = {
                    "category": search["category"],
                    "sort": "recency",
                    "verified_payment_only": True,
                    "limit": 10,
                }
            else:
                action = "search"
                params = {
                    "query": search["query"],
                    "sort": "recency",
                    "verified_payment_only": True,
                    "limit": 10,
                }
            if search["cursor"]:
                params["cursor"] = search["cursor"]
            calls.append(
                {
                    "name": "upwork__find_jobs",
                    "arguments": {"action": action, "org_uid": org_uid, "params": params},
                }
            )

        responses = run_upwork_batch(calls)
        next_active = []
        for search, response in zip(active, responses, strict=True):
            search["pages"] += 1
            if response.get("search_error"):
                search_errors.append(f"{search['id']} {search.get('precise') or search.get('kind', 'search')}")
                logging.warning("Search skipped after retries: %s", search_errors[-1])
            page_jobs = response.get("jobs", [])
            recent_jobs = [job for job in page_jobs if published_at(job) and published_at(job) > cutoff]
            for job in recent_jobs:
                if excluded_by_lane(job, search.get("exclude", [])):
                    continue
                if str(job["id"]) not in jobs_by_id:
                    lane_hits[search["id"]] = lane_hits.get(search["id"], 0) + 1
                jobs_by_id.setdefault(str(job["id"]), job)

            page_info = response.get("pageInfo", {})
            cursor = response.get("next_cursor") or page_info.get("endCursor")
            has_more = bool(response.get("hasMore") or page_info.get("hasNextPage"))
            oldest = min((published_at(job) for job in page_jobs if published_at(job)), default=None)
            if has_more and cursor and search["pages"] < 10 and oldest and oldest > cutoff:
                search["cursor"] = cursor
                next_active.append(search)
        active = next_active

    rejections: dict[str, int] = {}
    row_survivors = []
    for job in jobs_by_id.values():
        reason = row_rejection(job, config)
        if reason:
            key = "off-lane term" if reason.startswith("off-lane") else reason
            rejections[key] = rejections.get(key, 0) + 1
            continue
        row_survivors.append(job)

    # Rows whose record Upwork would not return last run are tried again before the cutoff
    # leaves them behind.
    known = {str(job["id"]) for job in row_survivors}
    for job in carry_rows or []:
        if str(job.get("id")) not in known and str(job.get("id")) not in jobs_by_id:
            row_survivors.append(job)
            known.add(str(job["id"]))

    fetched = fetch_full_records(org_uid, row_survivors, config)

    candidate_rows, details, unfetched = [], [], []
    for job, record in zip(row_survivors, fetched, strict=True):
        if record is None:
            unfetched.append(job)
            rejections["record not returned (rate limit), retried next run"] = (
                rejections.get("record not returned (rate limit), retried next run", 0) + 1)
            continue
        reason = record_rejection(record, config, job)
        if reason:
            key = "states a country or agency preference" if reason.startswith("states a preference") else reason
            rejections[key] = rejections.get(key, 0) + 1
            continue
        # The evaluator reads this instead of working the class out again.
        record["client_hiring_class"] = client_hiring_class(record, config)
        candidate_rows.append(job)
        details.append(record)
    logging.info(
        "Filter funnel: %d found, %d passed row filters, %d passed record filters; rejected: %s",
        len(jobs_by_id), len(row_survivors), len(candidate_rows),
        ", ".join(f"{count} {reason}" for reason, count in sorted(rejections.items(), key=lambda item: -item[1])) or "none",
    )

    return {
        "searches_completed": len(searches),
        "cutoff": isoformat(cutoff),
        "unique_recent_jobs": len(jobs_by_id),
        "new_jobs_by_lane": lane_hits,
        "skipped_searches": search_errors,
        "candidate_jobs": len(candidate_rows),
        "obvious_nonmatches_rejected": len(jobs_by_id) - len(candidate_rows),
        "filter_funnel": {
            "found": len(jobs_by_id),
            "passed_row_filters": len(row_survivors),
            "passed_record_filters": len(candidate_rows),
            "rejected_by_reason": rejections,
        },
        "search_results": candidate_rows,
        "full_job_records": details,
        "unfetched_rows": unfetched[:30],
    }


def within_active_windows(config: dict, now: dt.datetime) -> bool:
    """True when `now` falls inside one of the configured local-time windows (or none are set)."""
    windows = config.get("active_windows")
    if not windows:
        return True
    local = now.astimezone(ZoneInfo(str(config.get("active_windows_timezone", "UTC"))))
    minute = local.hour * 60 + local.minute
    for start, end in windows:
        start_hour, start_minute = (int(part) for part in str(start).split(":"))
        end_hour, end_minute = (int(part) for part in str(end).split(":"))
        if start_hour * 60 + start_minute <= minute < end_hour * 60 + end_minute:
            return True
    return False


def find_claude() -> str:
    override = os.environ.get("CLAUDE_BIN")
    if override:
        return override
    located = shutil.which("claude")
    if located:
        return located
    for fallback in (Path.home() / ".local/bin/claude", Path.home() / ".claude/local/claude"):
        if fallback.exists():
            return str(fallback)
    raise RuntimeError("Claude Code CLI was not found. Set CLAUDE_BIN to its absolute path.")


def evaluator_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for name in (
        "SLACK_WEBHOOK_URL",
        "SLACK_BOT_TOKEN",
        "SLACK_APP_TOKEN",
        "SLACK_CHANNEL_ID",
        "SLACK_APPROVER_USER_ID",
    ):
        environment.pop(name, None)
    preferred_bins = [str(Path(find_claude()).parent)]
    node = shutil.which("node")
    if node:
        preferred_bins.append(str(Path(node).parent))
    current_path = environment.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    environment["PATH"] = ":".join(dict.fromkeys([*preferred_bins, *current_path.split(":")]))
    return environment


def evaluator_schema() -> str:
    """The output schema without its `$schema` draft marker, which the Claude CLI validator rejects."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    schema.pop("$schema", None)
    return json.dumps(schema)


def evaluator_command(config: dict) -> list[str]:
    """Claude Code in print mode: read-only file tools, no MCP servers, structured JSON output."""
    command = [
        find_claude(),
        "-p",
        "--output-format",
        "json",
        "--json-schema",
        evaluator_schema(),
        "--model",
        str(config.get("claude_model", "claude-opus-5-5")),
        "--allowedTools",
        "Read,Grep,Glob",
        "--permission-mode",
        "dontAsk",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--add-dir",
        str(REPO_ROOT),
    ]
    budget = config.get("evaluator_max_budget_usd")
    if budget:
        command.extend(["--max-budget-usd", str(budget)])
    return command


def run_evaluator(config: dict, prompt: str) -> dict:
    result = subprocess.run(
        evaluator_command(config),
        cwd=ROOT,
        input=prompt,
        text=True,
        capture_output=True,
        env=evaluator_environment(),
        timeout=int(config.get("evaluator_timeout_seconds", 2700)),
        check=False,
    )
    if result.returncode != 0:
        error = (result.stderr.strip() or result.stdout.strip())[-4000:]
        raise RuntimeError(f"Claude evaluation failed with exit code {result.returncode}: {error}")
    try:
        envelope = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Claude evaluation returned invalid JSON: {result.stdout[-2000:]}") from exc
    if envelope.get("is_error"):
        raise RuntimeError(f"Claude evaluation failed: {str(envelope.get('result'))[-2000:]}")
    report = envelope.get("structured_output")
    if not isinstance(report, dict):
        raise RuntimeError("Claude evaluation returned no structured report")
    logging.info(
        "Claude evaluation finished in %s turns, cost $%.2f",
        envelope.get("num_turns"),
        float(envelope.get("total_cost_usd") or 0),
    )
    return report


def full_job_record(snapshot: dict, job_id: str) -> dict | None:
    for record in snapshot.get("full_job_records", []):
        posting = record.get("data", {}).get("marketplaceJobPosting", {})
        if str(posting.get("id")) == str(job_id):
            return record
    return None


def job_already_hired(snapshot: dict | None, job_id: str) -> bool:
    record = full_job_record(snapshot, job_id) if snapshot else None
    activity = ((record or {}).get("data", {}).get("marketplaceJobPosting", {})
                .get("activityStat", {}).get("jobActivity", {}))
    return int(activity.get("totalHired") or 0) > 0


def posted_budget_meets_minimum(job: dict, config: dict) -> bool:
    if not config.get("budget_gates", True):
        # Owner decision, 2026-11-23: price is a scoring input, never a gate.
        return True
    amounts = [float(value.replace(",", "")) for value in re.findall(
        r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)", str(job.get("budget_summary", ""))
    )]
    if not amounts:
        return False
    contract_type = str(job.get("contract_type", "")).casefold()
    if "hour" in contract_type:
        return max(amounts) >= float(config.get("minimum_hourly_rate_usd", 25))
    if "fixed" in contract_type:
        return max(amounts) >= float(config.get("minimum_fixed_budget_usd", 500))
    return False


def enrich_location_evidence(report: dict, snapshot: dict) -> None:
    for job in report.get("qualified_jobs", []):
        record = full_job_record(snapshot, str(job.get("job_id", "")))
        if not record:
            continue
        preferred = record.get("preferred_locations")
        if isinstance(preferred, dict) and "location_required" in preferred:
            job["preferred_locations"] = [str(country) for country in preferred.get("countries", [])]
            job["location_required"] = preferred["location_required"]
            job["location_evidence"] = "confirmed"
        elif record.get("can_apply") is True:
            job["preferred_locations"] = []
            job["location_required"] = False
            job["location_evidence"] = "platform_eligible"


def validate_location(job: dict, snapshot: dict) -> None:
    record = full_job_record(snapshot, str(job.get("job_id", "")))
    if not record:
        raise ValueError(f"Missing full job record for job {job.get('job_id')}")
    preferred = record.get("preferred_locations")
    if not isinstance(preferred, dict) or "location_required" not in preferred:
        if record.get("can_apply") is not True or job.get("location_evidence") != "platform_eligible":
            raise ValueError(f"Location eligibility unknown for job {job.get('job_id')}")
        return
    if job.get("location_evidence") != "confirmed":
        raise ValueError(f"Location evidence mismatch for job {job.get('job_id')}")
    live_countries = [str(country) for country in preferred.get("countries", [])]
    live_required = bool(preferred.get("location_required", False))
    reported_countries = [str(country) for country in job.get("preferred_locations", [])]
    reported_required = bool(job.get("location_required", False))
    if {country.casefold() for country in live_countries} != {
        country.casefold() for country in reported_countries
    } or live_required != reported_required:
        raise ValueError(f"Location evidence mismatch for job {job.get('job_id')}")
    if live_required and not live_countries:
        raise ValueError(f"Required location is unknown for job {job.get('job_id')}")
    if live_required and live_countries and not any(
        country.casefold() in ELIGIBLE_LOCATIONS for country in live_countries
    ):
        raise ValueError(f"Required location mismatch for job {job.get('job_id')}")


def location_summary(job: dict) -> str:
    if job.get("location_evidence") == "platform_eligible":
        return "Upwork says eligible; location preferences not returned. Confirm before preview"
    countries = [str(country) for country in job.get("preferred_locations", [])]
    if job.get("location_required"):
        return f"Required: {', '.join(countries) if countries else 'location not returned'}"
    if countries:
        return f"Eligible; {', '.join(countries)} preferred, not required"
    return "Eligible; no preferred country returned"


def activity_hold_reasons(job: dict, config: dict, snapshot: dict | None) -> list[str]:
    """Why a job's invites or interviews keep it out of Apply. Empty for a proven hirer."""
    record = full_job_record(snapshot, str(job.get("job_id", ""))) if snapshot else None
    hiring = client_hiring_class(record, config)
    if hiring == "proven":
        return []
    reasons = []
    invites = job.get("invites")
    if invites is None or (hiring == "unknown" and invites > int(config.get("maximum_client_invites", 0))):
        reasons.append("client invites need manual review")
    if job.get("interviews") is None or job.get("interviews") != 0:
        reasons.append("client interviews need manual review")
    return reasons


def boost_advice(job: dict, hiring: str, now: dt.datetime) -> str:
    """Boost only a proven hirer's post that is under an hour old; fixed price shows the larger lift."""
    if hiring != "proven":
        return "No boost: the client is not a proven hirer"
    posted = parse_timestamp(str(job.get("published_at") or ""), dt.datetime.min.replace(tzinfo=dt.timezone.utc))
    if now - posted > dt.timedelta(hours=1):
        return "No boost: the post is over an hour old"
    fixed = "fixed" in str(job.get("contract_type", "")).casefold()
    return ("Boost is worth it: proven hirer, under an hour old"
            + (", fixed price" if fixed else "") + ". Keep it to about 16 to 20 Connects")


def enrich_client_evidence(report: dict, snapshot: dict, config: dict, now: dt.datetime) -> None:
    for job in report.get("qualified_jobs", []):
        record = full_job_record(snapshot, str(job.get("job_id", "")))
        client = (record or {}).get("client_record") or {}
        hiring = client_hiring_class(record, config)
        job["client_hiring_class"] = hiring
        job["client_hire_rate_percent"] = client.get("hire_rate_percent")
        job["client_jobs_posted"] = client.get("jobs_posted")
        job["boost_advice"] = boost_advice(job, hiring, now)


def hiring_summary(job: dict) -> str:
    hiring = job.get("client_hiring_class")
    if hiring == "proven":
        return f"Proven hirer: {job.get('client_hire_rate_percent')}% hire rate over {job.get('client_jobs_posted')} posts"
    if hiring == "new":
        return f"New client: {job.get('client_jobs_posted')} posts, hire rate not meaningful yet"
    return "Hiring record not returned"


def review_from_application(job: dict, reason: str, snapshot: dict | None = None) -> dict:
    record = full_job_record(snapshot, str(job.get("job_id", ""))) if snapshot else None
    return {
        "job_id": str(job.get("job_id", "")),
        "url": str(job.get("url", "")),
        "title": str(job.get("title", "")),
        "published_at": str(job.get("published_at", "")),
        "total_score": int(job.get("total_score", 0)),
        "budget_summary": str(job.get("budget_summary", "")),
        "client_country": str(job.get("client_country", "")),
        "payment_verified": bool(job.get("payment_verified")),
        "can_apply": record.get("can_apply") if record else None,
        "proposal_count": job.get("proposal_count"),
        "invites": job.get("invites"),
        "closest_proof": str(job.get("closest_proof", "")),
        "proof_match_kind": str(job.get("proof_match_kind", "unknown")),
        "review_reason": reason,
        "proposal_draft": str(job.get("proposal", "")),
    }


def apply_application_quality_policy(report: dict, config: dict | None = None,
                                     snapshot: dict | None = None) -> None:
    """Hold individual unready applications without losing the rest of a sweep."""
    config = config or {}
    minimum = int(config.get("minimum_score", 30))
    review_minimum = int(config.get("minimum_review_score", 30))
    ready = []
    review = list(report.get("review_jobs", []))
    for job in report.get("qualified_jobs", []):
        reasons = []
        if job_already_hired(snapshot, str(job.get("job_id", ""))):
            report.setdefault("rejection_summary", []).append(
                f"Job {job.get('job_id')}: client has already hired for this posting."
            )
            continue
        proof_kind = job.get("proof_match_kind")
        cap = {"adjacent": 6, "unknown": 3}.get(proof_kind)
        if cap is not None and "proof_match_score" in job:
            job["proof_match_score"] = min(int(job["proof_match_score"]), cap)
            job["total_score"] = sum(int(job.get(key, 0)) for key in (
                "niche_fit_score", "proof_match_score", "client_quality_score",
                "competition_quality_score", "contract_upside_score",
            ))
            job["attack_class"] = "A" if job["total_score"] >= 40 else "B"
        # Scores and proposal counts are shown on the card but never gate a job; the owner decides.
        if not posted_budget_meets_minimum(job, config):
            reasons.append("posted budget missing or below the minimum")
        reasons.extend(activity_hold_reasons(job, config, snapshot))
        copy = " ".join([str(job.get("proposal", ""))] + [
            str(item.get("answer", "")) for item in job.get("screening_answers", [])
        ]).casefold()
        if any(marker in copy for marker in (
            "verified project record", "supplied materials", "available project record",
            "i will not invent", "i won't invent", "require confirmation",
            "requires confirmation",
        )):
            reasons.append("screening evidence or client-facing copy needs clarification")
        if reasons:
            note = f"Job {job.get('job_id')}: {'; '.join(reasons)}."
            report.setdefault("rejection_summary", []).append(note)
            if (job.get("total_score", 0) >= review_minimum and job.get("payment_verified")
                    and (snapshot is None or (full_job_record(snapshot, str(job.get("job_id", ""))) or {}).get("can_apply") is not False)
                    and str(job.get("client_country", "")).casefold() not in {
                        value.casefold() for value in config.get("excluded_client_countries", [])
                    }):
                review.append(review_from_application(job, "; ".join(reasons), snapshot))
        else:
            ready.append(job)
    report["qualified_jobs"] = sorted(ready, key=lambda job: (
        int(job.get("total_score", 0)), str(job.get("published_at", ""))
    ), reverse=True)
    seen = {str(job.get("job_id")) for job in ready}
    excluded = {value.casefold() for value in config.get("excluded_client_countries", [])}
    review = [job for job in review if (
        str(job.get("job_id")) not in seen
        and int(job.get("total_score", 0)) >= review_minimum
        and job.get("payment_verified") is True
        and job.get("can_apply") is not False
        and not job_already_hired(snapshot, str(job.get("job_id", "")))
        and str(job.get("client_country", "")).casefold() not in excluded
    )]
    review.sort(key=lambda job: (
        job.get("proof_match_kind") == "direct",
        job.get("proposal_count") is not None and int(job["proposal_count"]) <= 20,
        int(job.get("total_score", 0)),
        str(job.get("published_at", "")),
    ), reverse=True)
    deduplicated = []
    for job in review:
        job_id = str(job.get("job_id", ""))
        if job_id and job_id not in seen:
            deduplicated.append(job)
            seen.add(job_id)
    report["review_jobs"] = deduplicated[:int(config.get("maximum_review_jobs_per_run", 20))]


def validate_report(report: dict, config: dict, snapshot: dict | None = None) -> None:
    expected_searches = int(config["expected_searches_per_run"])
    completed_searches = int(report.get("searches_completed", -1))
    if completed_searches != expected_searches:
        raise ValueError(
            f"Incomplete sweep: completed {completed_searches} of {expected_searches} searches"
        )
    jobs = report.get("qualified_jobs")
    if not isinstance(jobs, list):
        raise ValueError("Sweep output has no qualified_jobs array")
    review_jobs = report.get("review_jobs")
    if not isinstance(review_jobs, list):
        raise ValueError("Sweep output has no review_jobs array")
    if len(jobs) > int(config["maximum_alerts_per_run"]):
        raise ValueError("Sweep output exceeded maximum_alerts_per_run")
    if len(review_jobs) > int(config.get("maximum_review_jobs_per_run", 20)):
        raise ValueError("Sweep output exceeded maximum_review_jobs_per_run")
    excluded = {country.casefold() for country in config["excluded_client_countries"]}
    apply_ids = {str(job.get("job_id")) for job in jobs}
    for job in jobs:
        if job.get("decision") != "Apply":
            raise ValueError(f"Non-Apply result returned for job {job.get('job_id')}")
        if str(job.get("client_country", "")).casefold() in excluded:
            raise ValueError(f"Excluded client country returned for job {job.get('job_id')}")
        if not job.get("payment_verified"):
            raise ValueError(f"Unverified client returned for job {job.get('job_id')}")
        holds = activity_hold_reasons(job, config, snapshot)
        if any("invites" in reason for reason in holds):
            raise ValueError(f"Job exceeds client invites limit for job {job.get('job_id')}")
        if any("interviews" in reason for reason in holds):
            raise ValueError(f"Job has interviews or unknown interview count for job {job.get('job_id')}")
        if not posted_budget_meets_minimum(job, config):
            raise ValueError(f"Job lacks a qualifying posted budget for job {job.get('job_id')}")
        if snapshot is not None:
            validate_location(job, snapshot)
            if job_already_hired(snapshot, str(job.get("job_id", ""))):
                raise ValueError(f"Job already hired {job.get('job_id')}")
        if not str(job.get("buyer_evaluation", "")).strip():
            raise ValueError(f"Missing buyer evaluation for job {job.get('job_id')}")
        if not str(job.get("pricing_rationale", "")).strip():
            raise ValueError(f"Missing pricing rationale for job {job.get('job_id')}")
        try:
            validate_proposal_copy(job, config)
            validate_screening_answers(job)
        except ValueError as exc:
            # The owner writes and sends his own proposals in alert-only mode, so a weak draft
            # must not cost him the alert.
            if not config.get("alerts_only"):
                raise
            logging.warning("Draft kept out of the alert: %s", exc)
            job["draft_issue"] = str(exc)
    for job in review_jobs:
        job_id = str(job.get("job_id"))
        if job_id in apply_ids:
            raise ValueError(f"Job appears in both Apply and Review: {job_id}")
        if int(job.get("total_score", 0)) < int(config["minimum_review_score"]):
            raise ValueError(f"Below-threshold review job {job_id}")
        if not job.get("payment_verified") or job.get("can_apply") is False:
            raise ValueError(f"Ineligible review job {job_id}")
        if str(job.get("client_country", "")).casefold() in excluded:
            raise ValueError(f"Excluded review job {job_id}")
        if not str(job.get("review_reason", "")).strip():
            raise ValueError(f"Review job missing reason {job_id}")
        if snapshot is not None and job_already_hired(snapshot, job_id):
            raise ValueError(f"Review job already hired {job_id}")
        if job.get("proof_match_kind") not in {"direct", "adjacent", "unknown"}:
            raise ValueError(f"Review job missing proof classification {job_id}")


def validate_screening_answers(job: dict) -> None:
    expected = int(job.get("screening_question_count", -1))
    answers = job.get("screening_answers")
    if not isinstance(answers, list) or len(answers) != expected:
        raise ValueError(
            f"Incomplete screening answers for job {job.get('job_id')}: "
            f"expected {expected}, received {len(answers) if isinstance(answers, list) else 0}"
        )
    for index, item in enumerate(answers, start=1):
        if not str(item.get("question", "")).strip():
            raise ValueError(f"Missing screening question {index} for job {job.get('job_id')}")
        if not str(item.get("answer", "")).strip():
            raise ValueError(f"Missing screening answer {index} for job {job.get('job_id')}")


# Project names a cover letter may cite, from `proof_names` in the workspace config. When the
# list is empty the named-proof check is skipped.
VERIFIED_PROOF_NAMES = PROFILE["proof_names"]


def validate_proposal_copy(job: dict, config: dict | None = None) -> None:
    proposal = str(job.get("proposal", "")).strip()
    job_id = job.get("job_id")
    if not proposal.startswith("Hi,\n\n"):
        raise ValueError(f"Proposal must start with a natural Hi greeting for job {job_id}")
    if not proposal.endswith(SIGN_OFF):
        raise ValueError(f"Proposal must end with the configured sign-off for job {job_id}")
    if "—" in proposal or "–" in proposal:
        raise ValueError(f"Proposal contains an em dash or en dash for job {job_id}")
    words = proposal.split()
    maximum_words = int((config or {}).get("maximum_proposal_words", 250))
    if not 60 <= len(words) <= maximum_words:
        raise ValueError(f"Proposal length must be 60 to {maximum_words} words for job {job_id}")
    if VERIFIED_PROOF_NAMES and not any(
            name.casefold() in proposal.casefold() for name in VERIFIED_PROOF_NAMES):
        raise ValueError(f"Proposal is missing one named verified proof point for job {job_id}")
    body = proposal.removesuffix(SIGN_OFF).rstrip()
    if "?" not in body:
        raise ValueError(f"Proposal is missing a job-specific question for job {job_id}")
    opening = proposal.split("\n\n", 2)[1].casefold()
    blocked_openings = (
        "your emphasis on",
        "exactly the right way",
        "i read your job",
        "i am excited",
        "i'm excited",
    )
    if any(phrase in opening for phrase in blocked_openings):
        raise ValueError(f"Proposal uses a generic or praise-led opening for job {job_id}")


def get_keychain_value(service: str) -> str | None:
    env_names = {
        KEYCHAIN_SERVICE: "SLACK_WEBHOOK_URL",
        SLACK_BOT_TOKEN_SERVICE: "SLACK_BOT_TOKEN",
        SLACK_CHANNEL_ID_SERVICE: "SLACK_CHANNEL_ID",
    }
    env_value = os.environ.get(env_names.get(service, ""))
    if env_value:
        return env_value
    env_name = env_names.get(service)
    if env_name and LINUX_SLACK_ENV_PATH.exists():
        try:
            for raw_line in LINUX_SLACK_ENV_PATH.read_text(encoding="utf-8").splitlines():
                name, separator, value = raw_line.partition("=")
                if separator and name.strip() == env_name:
                    return value.strip() or None
        except OSError:
            pass
    if shutil.which("security") is None:
        return None
    result = subprocess.run(
        ["security", "find-generic-password", "-a", os.environ.get("USER", "mac"),
         "-s", service, "-w"],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def get_slack_webhook() -> str | None:
    return get_keychain_value(KEYCHAIN_SERVICE)


def get_slack_bot_config() -> tuple[str, str] | None:
    token = get_keychain_value(SLACK_BOT_TOKEN_SERVICE)
    channel = get_keychain_value(SLACK_CHANNEL_ID_SERVICE)
    return (token, channel) if token and channel else None


def escape_slack(value: object) -> str:
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_slack_message(job: dict, alerts_only: bool = False) -> str:
    body = (
        f"*Upwork Apply: <{job['url']}|{escape_slack(job['title'])}>*\n"
        f"*{job['attack_class']}-class | {job['total_score']}/50 | {escape_slack(job['budget_summary'])}*\n"
        f"{job['proposal_count'] if job['proposal_count'] is not None else 'unknown'} proposals | {job['interviews']} interviews | "
        f"{job['connects_cost']} Connects\n"
        f"Client: {escape_slack(job['client_country'])} | "
        f"${job['client_total_spend_usd']:,.0f} spent | "
        f"{job['client_jobs_with_hires']} jobs with hires\n"
        f"{escape_slack(hiring_summary(job))}\n"
        f"Client evidence: {escape_slack(job['client_relevant_posting_evidence'])}\n"
        f"Location: {escape_slack(location_summary(job))}\n"
        f"Buyer read: {escape_slack(job['buyer_evaluation'])}\n"
        f"Bid: {escape_slack(job['recommended_bid'])} | {escape_slack(job['pricing_rationale'])}\n"
        f"Why: {escape_slack(job['reason'])}\n"
        f"Proof: {escape_slack(job['closest_proof'])}\n"
        f"{escape_slack(job.get('boost_advice', ''))}"
    )
    next_step = ("\n\n*Next:* open the job, check it, and bid yourself." if alerts_only
                 else f"\n\n*Next:* `upwork-proposal review {job['job_id']}`")
    return body[: 3900 - len(next_step)] + next_step


def slack_text_chunks(value: str, maximum: int = 2800) -> list[str]:
    chunks = []
    remaining = value
    while len(remaining) > maximum:
        split_at = remaining.rfind("\n", 0, maximum)
        if split_at < maximum // 2:
            split_at = maximum
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def format_slack_blocks(job: dict, alerts_only: bool = False) -> list[dict]:
    summary = (
        ("*QUICK WIN: small, well-specified, low competition*\n" if job.get("quick_win") else "")
        + f"*<{job['url']}|{escape_slack(job['title'])}>*\n"
        f"*{job['attack_class']}-class | {job['total_score']}/50 | "
        f"{escape_slack(job['budget_summary'])}*\n"
        f"{job['proposal_count'] if job['proposal_count'] is not None else 'unknown'} proposals | {job['interviews']} interviews | "
        f"{job['connects_cost']} Connects\n"
        f"Client: {escape_slack(job['client_country'])} | "
        f"${job['client_total_spend_usd']:,.0f} spent | "
        f"{job['client_jobs_with_hires']} jobs with hires\n"
        f"{escape_slack(hiring_summary(job))}\n"
        f"Location: {escape_slack(location_summary(job))}\n"
        f"Buyer read: {escape_slack(job['buyer_evaluation'])}\n"
        f"Bid: {escape_slack(job['recommended_bid'])}\n"
        f"Pricing: {escape_slack(job['pricing_rationale'])}\n"
        f"Why: {escape_slack(job['reason'])}\n"
        f"Proof: {escape_slack(job['closest_proof'])}\n"
        f"{escape_slack(job.get('boost_advice', ''))}"
    )
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": "Upwork opportunity", "emoji": False}},
        {"type": "section", "text": {"type": "mrkdwn", "text": summary[:2900]}},
    ]
    if alerts_only:
        # Alert only: the owner checks the job and bids himself, so there is no proposal button.
        return blocks
    blocks.append({
        "type": "actions",
        "block_id": "proposal_actions",
        "elements": [{
            "type": "button",
            "action_id": "proposal_prepare",
            "style": "primary",
            "text": {"type": "plain_text", "text": "Make proposal", "emoji": False},
            "value": str(job["job_id"]),
            "confirm": {
                "title": {"type": "plain_text", "text": "Prepare Upwork preview?", "emoji": False},
                "text": {
                    "type": "mrkdwn",
                    "text": "This creates an unboosted Upwork preview with no files and four automatically ranked portfolio highlights. It does not submit the proposal.",
                },
                "confirm": {"type": "plain_text", "text": "Prepare", "emoji": False},
                "deny": {"type": "plain_text", "text": "Cancel", "emoji": False},
            },
        }],
    })
    return blocks[:50]


def format_review_message(job: dict) -> str:
    message = (
        f"Upwork Review: {job['title']}\n{job['url']}\n"
        f"Score: {job['total_score']}/50 | {job['budget_summary']} | "
        f"Proposals: {job['proposal_count'] if job['proposal_count'] is not None else 'unknown'} | "
        f"Invites: {job['invites'] if job['invites'] is not None else 'unknown'}\n"
        f"Proof: {job['closest_proof']}\n"
        f"Needs review: {job['review_reason']}\n"
        "Make proposal and Submit are paused until the listed checks are resolved."
    )
    if job.get("proposal_draft"):
        message += f"\n\nProvisional cover letter (not ready to submit):\n{job['proposal_draft']}"
    return message[:3900]


def format_review_blocks(job: dict) -> list[dict]:
    summary = (
        f"*<{job['url']}|{escape_slack(job['title'])}>* | "
        f"{job['total_score']}/50 | {escape_slack(job['budget_summary'])}\n"
        f"Proposals: {job['proposal_count'] if job['proposal_count'] is not None else 'unknown'} | "
        f"Invites: {job['invites'] if job['invites'] is not None else 'unknown'}\n"
        f"Proof: {escape_slack(job['closest_proof'])}\n"
        f"Needs review: {escape_slack(job['review_reason'])}\n"
        "Make proposal and Submit are paused until the listed checks are resolved."
    )
    return [
        {"type": "header", "text": {"type": "plain_text", "text": "Upwork review opportunity", "emoji": False}},
        {"type": "section", "text": {"type": "mrkdwn", "text": summary[:2900]}},
        {"type": "actions", "elements": [{
            "type": "button",
            "action_id": "review_open",
            "text": {"type": "plain_text", "text": "Preview review", "emoji": False},
            "value": str(job["job_id"]),
        }]},
    ]


def post_to_slack(webhook: str, text: str) -> None:
    payload = json.dumps({"text": text, "unfurl_links": False}).encode("utf-8")
    request = urllib.request.Request(
        webhook,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8", errors="replace")
            if response.status >= 300 or body.strip() != "ok":
                raise RuntimeError(f"Slack returned HTTP {response.status}: {body}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Slack notification failed: {exc}") from exc


def post_to_slack_bot(token: str, channel: str, text: str, blocks: list[dict] | None = None) -> None:
    payload = {"channel": channel, "text": text, "unfurl_links": False}
    if blocks:
        payload["blocks"] = blocks
    request = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode("utf-8", errors="replace"))
            if response.status >= 300 or not body.get("ok"):
                raise RuntimeError(f"Slack bot returned HTTP {response.status}: {body.get('error', body)}")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Slack bot notification failed: {exc}") from exc


def early_alert_jobs(snapshot: dict, state: dict, config: dict) -> list[dict]:
    """Jobs that passed every local filter and have not been announced yet, newest first."""
    if not config.get("early_alerts", True):
        return []
    seen = set(state.get("notified_early_job_ids", [])) | set(state.get("notified_job_ids", []))
    records = {
        str(record.get("data", {}).get("marketplaceJobPosting", {}).get("id")): record
        for record in snapshot.get("full_job_records", [])
    }
    fresh = [
        {**row, "_record": records.get(str(row.get("id")), {})}
        for row in snapshot.get("search_results", [])
        if str(row.get("id")) not in seen
    ]
    fresh.sort(key=lambda job: str(job.get("published_date") or job.get("created_date") or ""), reverse=True)
    return fresh[:int(config.get("maximum_early_alerts_per_run", 10))]


def minutes_since(job: dict, now: dt.datetime) -> str:
    posted = published_at(job)
    if not posted:
        return "age unknown"
    minutes = max(0, int((now - posted).total_seconds() // 60))
    return f"{minutes} min ago" if minutes < 120 else f"{minutes // 60} h ago"


def format_early_message(job: dict, now: dt.datetime) -> str:
    """A short heads-up sent the moment a job clears the filters, before any scoring or draft."""
    client = job.get("client") or {}
    record = job.get("_record") or {}
    activity = (record.get("data", {}).get("marketplaceJobPosting", {})
                .get("activityStat", {}).get("jobActivity", {}) or {})
    budget = job.get("budget") or "no budget posted"
    client_bits = [str(client.get("country") or "country unknown")]
    if client.get("total_spent"):
        client_bits.append(f"{client['total_spent']} spent")
    if client.get("total_hires") is not None:
        client_bits.append(f"{client['total_hires']} hires")
    if client.get("rating"):
        client_bits.append(f"{client['rating']} rating")
    lines = [
        f"*New job found, not scored yet:* <{job.get('url', '')}|{escape_slack(job.get('title', 'Untitled'))}>",
        f"{minutes_since(job, now)} | {escape_slack(budget)} ({escape_slack(job.get('job_type', 'type unknown'))}) | "
        f"{escape_slack(job.get('proposals_tier') or 'proposals unknown')} proposals",
        f"Client: {escape_slack(', '.join(client_bits))}",
        f"Invites {activity.get('invitesSent', 'unknown')} | Interviewing {activity.get('totalInvitedToInterview', 'unknown')}"
        + (f" | {record['connects_cost']} Connects" if record.get("connects_cost") is not None else ""),
        "Passed the local filters only. The scored card and draft follow if it qualifies.",
    ]
    return "\n".join(lines)


def send_early_alerts(snapshot: dict, state: dict, config: dict, now: dt.datetime,
                      bot_config: tuple[str, str] | None, webhook: str | None) -> list[str]:
    """Post heads-up alerts and record them at once, so a later failure cannot repeat them."""
    jobs = early_alert_jobs(snapshot, state, config)
    if not jobs or (not bot_config and not webhook):
        return []
    sent = []
    for job in jobs:
        text = format_early_message(job, now)
        try:
            if bot_config:
                post_to_slack_bot(*bot_config, text)
            else:
                post_to_slack(webhook, text)
        except Exception as exc:  # an early alert must never stop the sweep
            logging.warning("Early alert failed for job %s: %s", job.get("id"), exc)
            continue
        sent.append(str(job.get("id")))
    if sent:
        merged = list(dict.fromkeys(list(state.get("notified_early_job_ids", [])) + sent))[-1000:]
        state["notified_early_job_ids"] = merged
        write_json_atomic(STATE_PATH, state)
        logging.info("Sent %d early alerts", len(sent))
    return sent


def unseen_jobs(report: dict, state: dict) -> list[dict]:
    notified = set(state.get("notified_job_ids", []))
    return [job for job in report.get("qualified_jobs", []) if job.get("job_id") not in notified]


def unseen_review_jobs(report: dict, state: dict) -> list[dict]:
    notified = set(state.get("notified_review_job_ids", []))
    notified.update(state.get("notified_job_ids", []))
    return [job for job in report.get("review_jobs", []) if job.get("job_id") not in notified]


def save_report(report: dict, now: dt.datetime) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    write_json_atomic(path, report)
    return path


def check_setup() -> int:
    config = load_json(CONFIG_PATH, {})
    errors = []
    for path in (CONFIG_PATH, PROMPT_PATH, SCHEMA_PATH):
        if not path.exists():
            errors.append(f"missing {path}")
    try:
        claude = find_claude()
    except RuntimeError as exc:
        errors.append(str(exc))
        claude = "not found"
    upwork_mcp = False
    try:
        probe = subprocess.run(
            ["node", str(UPWORK_CLIENT_PATH)],
            input=json.dumps({"action": "list_tools"}),
            text=True,
            capture_output=True,
            env=evaluator_environment(),
            timeout=60,
            check=False,
        )
        tools = json.loads(probe.stdout).get("tools", []) if probe.returncode == 0 else []
        upwork_mcp = any(tool.get("name") == "upwork__find_jobs" for tool in tools)
    except (json.JSONDecodeError, subprocess.TimeoutExpired):
        upwork_mcp = False
    if not upwork_mcp:
        errors.append("Read-only Upwork MCP collector is unavailable")
    webhook = get_slack_webhook()
    bot_config = get_slack_bot_config()
    print(f"Claude Code: {claude}")
    print(f"Upwork MCP: {'enabled' if upwork_mcp else 'not enabled'}")
    print(f"Upwork org: {config.get('account_org_uid', 'not configured')}")
    print(f"Slack webhook: {'configured' if webhook else 'not configured'}")
    print(f"Slack interactive bot: {'configured' if bot_config else 'not configured'}")
    print(f"Scheduler interval: {config.get('interval_seconds', 'unknown')} seconds")
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check local configuration")
    parser.add_argument("--dry-run", action="store_true", help="run the sweep without Slack notifications")
    parser.add_argument(
        "--lookback-hours",
        type=float,
        help="override the saved cutoff for a manual preview; does not change scheduled lookback",
    )
    parser.add_argument("--notify-test", action="store_true", help="send a Slack test message and exit")
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="timer run: exit quietly outside the active_windows in config.json",
    )
    args = parser.parse_args()

    if args.check:
        return check_setup()

    webhook = get_slack_webhook()
    bot_config = get_slack_bot_config()
    if args.notify_test:
        if bot_config:
            post_to_slack_bot(*bot_config, "Upwork sweep automation is connected. Interactive alerts are enabled.")
            print("Interactive Slack test sent.")
            return 0
        if not webhook:
            print("Slack is not configured. Run an automation installer first.", file=sys.stderr)
            return 1
        post_to_slack(webhook, "Upwork sweep automation is connected. Read-only alerts are enabled.")
        print("Slack test sent.")
        return 0

    config = load_json(CONFIG_PATH, {})
    if args.scheduled and not within_active_windows(config, utc_now()):
        return 0

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with LOCK_PATH.open("w", encoding="utf-8") as lock_handle:
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logging.info("Another sweep is still running; skipping this interval.")
            return 0

        state = load_json(STATE_PATH, {"notified_job_ids": []})
        now = utc_now()
        if args.lookback_hours is not None:
            if args.lookback_hours <= 0:
                parser.error("--lookback-hours must be greater than zero")
            maximum_manual_hours = int(config["maximum_manual_lookback_seconds"]) / 3600
            if args.lookback_hours > maximum_manual_hours:
                parser.error(
                    f"--lookback-hours cannot exceed {maximum_manual_hours:g} hours"
                )
            cutoff = now - dt.timedelta(hours=args.lookback_hours)
        else:
            cutoff = calculate_cutoff(config, state, now)
        logging.info("Starting sweep from %s", isoformat(cutoff))
        started = time.monotonic()
        snapshot = collect_marketplace_snapshot(config, cutoff, carry_rows=state.get("pending_rows"))
        collected = time.monotonic()
        logging.info(
            "Collected %d recent jobs and %d full records across %d searches in %.0fs",
            snapshot["unique_recent_jobs"],
            snapshot["candidate_jobs"],
            snapshot["searches_completed"],
            collected - started,
        )
        if not args.dry_run:
            # Tell the owner now; scoring and drafting below can take minutes.
            send_early_alerts(snapshot, state, config, now, bot_config, webhook)
        if not snapshot["candidate_jobs"]:
            # Nothing new since the last run: skip Claude entirely so quiet intervals cost nothing.
            report = {
                "run_at": isoformat(now),
                "cutoff": isoformat(cutoff),
                "searches_completed": snapshot["searches_completed"],
                "unique_jobs_reviewed": 0,
                "qualified_jobs": [],
                "review_jobs": [],
                "rejection_summary": ["No new candidate jobs since the previous sweep."],
            }
        else:
            prompt = render_prompt(config, cutoff, now, snapshot)
            report = run_evaluator(config, prompt)
            logging.info("Evaluator took %.0fs for %d jobs", time.monotonic() - collected,
                         snapshot["candidate_jobs"])
        enrich_location_evidence(report, snapshot)
        enrich_client_evidence(report, snapshot, config, now)
        apply_application_quality_policy(report, config, snapshot)
        validate_report(report, config, snapshot)
        report_path = save_report(report, now)
        fresh = unseen_jobs(report, state)
        fresh_review = unseen_review_jobs(report, state)[:int(config["maximum_review_alerts_per_run"])]

        if not args.dry_run:
            if (fresh or fresh_review) and not bot_config and not webhook:
                raise RuntimeError("Jobs found, but Slack is not configured")
            for job in fresh:
                if bot_config:
                    post_to_slack_bot(
                        *bot_config,
                        f"Upwork opportunity: {job['title']}",
                        format_slack_blocks(job, bool(config.get("alerts_only"))),
                    )
                else:
                    post_to_slack(webhook, format_slack_message(job, bool(config.get("alerts_only"))))
            for job in fresh_review:
                if bot_config:
                    post_to_slack_bot(*bot_config, f"Upwork review: {job['title']}", format_review_blocks(job))
                else:
                    post_to_slack(webhook, format_review_message(job))
            if not fresh and not fresh_review and config.get("notify_when_empty"):
                message = f"Upwork sweep complete: no Apply or Review jobs since {isoformat(cutoff)}."
                if bot_config:
                    post_to_slack_bot(*bot_config, message)
                elif webhook:
                    post_to_slack(webhook, message)

        if not args.dry_run:
            notified = list(state.get("notified_job_ids", []))
            notified.extend(job["job_id"] for job in fresh)
            notified_review = list(state.get("notified_review_job_ids", []))
            notified_review.extend(job["job_id"] for job in fresh_review)
            next_state = {
                "last_completed_at": isoformat(now),
                "notified_job_ids": list(dict.fromkeys(notified))[-1000:],
                "notified_review_job_ids": list(dict.fromkeys(notified_review))[-1000:],
                "notified_early_job_ids": list(state.get("notified_early_job_ids", []))[-1000:],
                "pending_rows": snapshot.get("unfetched_rows", []),
                "last_report": str(report_path.relative_to(REPO_ROOT)),
                "last_qualified_count": len(report.get("qualified_jobs", [])),
                "last_review_count": len(report.get("review_jobs", [])),
                "last_new_alert_count": len(fresh),
                "last_new_review_alert_count": len(fresh_review),
            }
            write_json_atomic(STATE_PATH, next_state)
        logging.info("Sweep complete: %d reviewed, %d qualified, %d review, %d new alerts",
                     report.get("unique_jobs_reviewed", 0), len(report.get("qualified_jobs", [])),
                     len(report.get("review_jobs", [])), len(fresh) + len(fresh_review))
        print(json.dumps({"report": str(report_path), "qualified": len(report.get("qualified_jobs", [])),
                          "review": len(report.get("review_jobs", [])),
                          "new_alerts": len(fresh) + len(fresh_review)}, indent=2))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # launchd needs a clear non-zero result and log line
        logging.exception("Sweep failed: %s", exc)
        raise SystemExit(1)
