#!/usr/bin/env python3
"""Review, preview, and explicitly confirm one Upwork MCP proposal."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

try:
    from .run_sweep import validate_proposal_copy
except ImportError:  # Direct execution from this directory.
    from run_sweep import validate_proposal_copy


try:
    from .workspace import CONFIG_PATH, WORKSPACE, load_profile
except ImportError:  # Direct execution from this directory.
    from workspace import CONFIG_PATH, WORKSPACE, load_profile

AUTOMATION_DIR = Path(__file__).resolve().parent
REPO_ROOT = AUTOMATION_DIR.parents[1]
ROOT = WORKSPACE
RUNTIME_DIR = AUTOMATION_DIR / "runtime"
REPORTS_DIR = RUNTIME_DIR / "reports"
PENDING_PATH = RUNTIME_DIR / "pending-proposal.json"
HIGHLIGHTS_CACHE_PATH = RUNTIME_DIR / "highlights-cache.json"
HIGHLIGHTS_CACHE_HOURS = 24
EXPIRED_PREVIEWS_DIR = RUNTIME_DIR / "expired-proposal-previews"
RECEIPTS_DIR = RUNTIME_DIR / "proposal-receipts"
CLIENT_PATH = AUTOMATION_DIR / "upwork_proposal_client.mjs"
PREVIEW_MAX_AGE = dt.timedelta(minutes=15)  # matches Upwork preview expiry
UNRESOLVED_MARKERS = ("[confirm", "todo:", "tbd")
PROFILE = load_profile()
HOME_COUNTRY = PROFILE["country"]
# Which portfolio items to attach for which kind of job: `portfolio_rules` (keywords -> titles)
# and `portfolio_default_order` in the workspace config. Titles must match the live profile.
AUTO_PORTFOLIO_RULES = PROFILE["portfolio_rules"]
DEFAULT_PORTFOLIO_ORDER = PROFILE["portfolio_default_order"]
PROFILE_HIGHLIGHT_LIMIT = 4


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def isoformat(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_timestamp(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
        temporary = Path(handle.name)
    temporary.replace(path)


def parse_mcp_result(result: dict) -> dict:
    if result.get("isError"):
        raise RuntimeError(f"Upwork MCP tool error: {json.dumps(result, ensure_ascii=True)}")
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for item in result.get("content", []):
        if item.get("type") != "text":
            continue
        text = item.get("text", "")
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"text": text}
    raise RuntimeError("Upwork MCP returned no readable payload")


def run_bridge(calls: list[dict], timeout: int = 180) -> list[dict]:
    return run_client({"action": "batch", "calls": calls}, timeout)


def run_client(request: dict, timeout: int = 180) -> list[dict]:
    result = subprocess.run(
        ["node", str(CLIENT_PATH)],
        cwd=ROOT,
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Upwork proposal client failed: {result.stderr.strip()[-2000:]}")
    payload = json.loads(result.stdout)
    parsed = [parse_mcp_result(item) for item in payload.get("results", [])]
    for item in parsed:
        if str(item.get("status", "")).lower() == "error" or item.get("isError"):
            raise RuntimeError(f"Upwork MCP error: {json.dumps(item, ensure_ascii=True)}")
    return parsed


def find_report(job_id: str, report_arg: str | None = None) -> tuple[Path, dict]:
    paths = [Path(report_arg).expanduser()] if report_arg else sorted(REPORTS_DIR.glob("*.json"), reverse=True)
    for path in paths:
        if not path.is_absolute():
            path = REPO_ROOT / path
        if not path.exists():
            continue
        report = load_json(path)
        for job in report.get("qualified_jobs", []):
            if str(job.get("job_id")) == str(job_id):
                return path, job
    raise ValueError(f"No qualified sweep result found for job {job_id}")


def validate_job(job: dict, config: dict) -> None:
    if job.get("decision") != "Apply":
        raise ValueError("Only jobs marked Apply can enter proposal submission")
    # Score and proposal count are information for the owner, not gates.
    if job.get("invites") is None or int(job["invites"]) > int(config.get("maximum_client_invites", 0)):
        raise ValueError("Job exceeds the configured client-invite limit")
    if job.get("interviews") != 0:
        raise ValueError("Job has interviews or an unknown interview count")
    contract_type = str(job.get("contract_type", "")).casefold()
    amounts = [float(value.replace(",", "")) for value in re.findall(
        r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)", str(job.get("budget_summary", ""))
    )]
    if not amounts or (
        "hour" in contract_type and max(amounts) < float(config.get("minimum_hourly_rate_usd", 25))
    ) or (
        "fixed" in contract_type and max(amounts) < float(config.get("minimum_fixed_budget_usd", 500))
    ) or not ("hour" in contract_type or "fixed" in contract_type):
        raise ValueError("Job lacks a qualifying posted budget")
    if not job.get("payment_verified"):
        raise ValueError("Client payment is not verified")
    excluded = {value.casefold() for value in config.get("excluded_client_countries", [])}
    if str(job.get("client_country", "")).casefold() in excluded:
        raise ValueError("Client country is excluded")


def reject_unresolved(text: str, label: str) -> None:
    lowered = text.casefold()
    marker = next((item for item in UNRESOLVED_MARKERS if item in lowered), None)
    if marker:
        raise ValueError(f"{label} contains unresolved marker: {marker}")


def proposal_text(job: dict, proposal_file: str | None, strip_answer_section: bool = False) -> str:
    text = Path(proposal_file).expanduser().read_text(encoding="utf-8") if proposal_file else str(job["proposal"])
    text = text.strip()
    if strip_answer_section:
        answer_heading = re.search(r"(?im)^\s*Answers to your questions:\s*$", text)
        if answer_heading:
            text = text[:answer_heading.start()].rstrip()
    if not text or len(text) > 5000:
        raise ValueError("Cover letter must contain 1 to 5000 characters")
    reject_unresolved(text, "cover letter")
    validate_proposal_copy({**job, "proposal": text})
    return text


def proposal_answers(job: dict, answers_file: str | None) -> list[dict]:
    if answers_file:
        payload = load_json(Path(answers_file).expanduser())
        answers = payload.get("screening_answers", payload) if isinstance(payload, dict) else payload
    else:
        answers = job.get("screening_answers", [])
    if not isinstance(answers, list) or len(answers) != int(job.get("screening_question_count", -1)):
        raise ValueError("Every screening question needs one answer")
    for item in answers:
        if not str(item.get("question", "")).strip() or not str(item.get("answer", "")).strip():
            raise ValueError("Screening questions and answers cannot be blank")
        reject_unresolved(str(item["answer"]), "screening answer")
    return answers


def parse_amount(value: str) -> float:
    match = re.search(r"\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", value)
    if not match:
        raise ValueError("Could not infer the bid. Pass --amount explicitly")
    amount = float(match.group(1).replace(",", ""))
    if amount <= 0:
        raise ValueError("Bid amount must be greater than zero")
    return amount


def validate_discounted_bid(job: dict, amount: float, allow_ceiling: bool = False) -> None:
    """Keep recommendations below the ceiling; permit an explicit equal-ceiling edit."""
    contract_type = str(job.get("contract_type", "")).casefold()
    summary = str(job.get("budget_summary", ""))
    posted_amounts = [float(value.replace(",", "")) for value in re.findall(
        r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)", summary
    )]
    if not posted_amounts and summary.strip() and not re.search(
        r"\b(not stated|not specified|unspecified|unknown|not provided)\b", summary, re.I
    ):
        raise ValueError("Posted budget could not be verified; review the live job before preview")
    if "hour" in contract_type:
        if posted_amounts and (amount > max(posted_amounts) or (amount == max(posted_amounts) and not allow_ceiling)):
            raise ValueError("Hourly bid must be below the client's posted maximum unless explicitly edited to match it")
        if len(posted_amounts) >= 2 and amount < min(posted_amounts):
            raise ValueError("Hourly bid cannot be below the client's posted range")
    elif "fixed" in contract_type and posted_amounts:
        ceiling = max(posted_amounts)
        if amount > ceiling or (amount == ceiling and not allow_ceiling):
            raise ValueError("Fixed bid must be below the client's posted budget unless explicitly edited to match it")
    elif "fixed" not in contract_type:
        raise ValueError("Contract type is unknown; verify pricing before preview")


def tracked_monthly_connects(now: dt.datetime | None = None) -> int:
    """Local submitted receipts only; excludes manual activity and actual boost settlement."""
    month = (now or utc_now()).strftime("%Y-%m")
    total = 0
    for path in RECEIPTS_DIR.glob("*.json"):
        try:
            receipt = load_json(path)
            if str(receipt.get("submitted_at", ""))[:7] != month:
                continue
            cost = find_key(receipt.get("upwork_preview", {}), "connects_cost")
            total += int(cost or 0) + int(receipt.get("boost_connects") or 0)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    return total


def preview_connects_total(pending: dict) -> int | None:
    cost = find_key(pending.get("upwork_preview", {}), "connects_cost")
    if cost is None:
        return None
    return int(cost) + int(pending.get("boost_connects") or 0)


def contains_job_reference(payload: object, job_id: str) -> bool:
    if isinstance(payload, dict):
        return any(contains_job_reference(value, job_id) for value in payload.values())
    if isinstance(payload, list):
        return any(contains_job_reference(value, job_id) for value in payload)
    return str(payload) == str(job_id)


def preflight(job_id: str, org_uid: str, maximum_client_invites: int = 0) -> dict:
    responses = run_client({"action": "preflight", "job_id": job_id, "org_uid": org_uid}, timeout=300)
    if len(responses) < 3:
        raise RuntimeError("Upwork preflight returned incomplete results")
    details, invitations, highlights = responses[:3]
    if contains_job_reference(invitations, job_id):
        raise ValueError("A direct invitation exists for this job; create-proposal flow is blocked")
    if details.get("can_apply") is False:
        raise ValueError("Upwork reports that this account cannot apply to the job")
    preferred = details.get("preferred_locations")
    if isinstance(preferred, dict) and preferred.get("location_required"):
        countries = {str(value).casefold() for value in preferred.get("countries", [])}
        if not countries:
            raise ValueError("The live job requires a location but allowed countries are missing")
        if countries and HOME_COUNTRY and not countries.intersection(
                {HOME_COUNTRY.casefold(), "worldwide", "global"}):
            raise ValueError(f"The live job requires a location outside {HOME_COUNTRY}")
    activity = details.get("data", {}).get("marketplaceJobPosting", {}).get("activityStat", {}).get("jobActivity", {})
    if int(activity.get("totalHired") or 0) > 0:
        raise ValueError("The client has already hired for this posting")
    invites = activity.get("invitesSent")
    if invites is None or int(invites) > maximum_client_invites:
        raise ValueError("The live job exceeds the configured client-invite limit or invite data is missing")

    if details.get("applied") is True:
        raise ValueError("An existing proposal already references this job")
    return {"details": details, "highlights": highlights}


def cached_highlights(org_uid: str) -> dict:
    """Profile highlights change rarely, so reuse them for a day instead of calling Upwork per preview."""
    if HIGHLIGHTS_CACHE_PATH.exists():
        cached = load_json(HIGHLIGHTS_CACHE_PATH)
        fetched = dt.datetime.fromisoformat(str(cached.get("fetched_at", "1970-01-01T00:00:00+00:00")))
        if utc_now() - fetched < dt.timedelta(hours=HIGHLIGHTS_CACHE_HOURS) and cached.get("highlights"):
            return cached["highlights"]
    highlights = run_bridge([{
        "name": "upwork__get_profile",
        "arguments": {"action": "list_highlights", "org_uid": org_uid, "params": {}},
    }])[0]
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    write_json_atomic(HIGHLIGHTS_CACHE_PATH, {"fetched_at": utc_now().isoformat(), "highlights": highlights})
    return highlights


def selected_job(job_id: str, report_arg: str | None) -> tuple[dict, Path, dict]:
    config = load_json(CONFIG_PATH)
    report_path, job = find_report(job_id, report_arg)
    validate_job(job, config)
    return config, report_path, job


def highlight_ids(payload: dict) -> tuple[set[str], set[str]]:
    certificates = {str(item["id"]) for item in payload.get("certificates", []) if item.get("id")}
    projects = {str(item["id"]) for item in payload.get("portfolio_projects", []) if item.get("id")}
    return certificates, projects


def auto_highlights(job: dict, payload: dict) -> tuple[list[str], list[str], list[str]]:
    text = " ".join(
        str(job.get(key, ""))
        for key in ("title", "closest_proof")
    ).casefold()
    projects_by_name = {
        str(item.get("title")): str(item.get("id"))
        for item in payload.get("portfolio_projects", [])
        if item.get("id") and item.get("title")
    }
    project_ids: list[str] = []
    names: list[str] = []
    families: set[str] = set()
    normalized_names: set[str] = set()
    deferred: list[str] = []

    def add_project(name: str, allow_similar: bool = False) -> None:
        project_id = projects_by_name.get(name)
        normalized = " ".join(name.casefold().split())
        family = "fintech" if normalized.startswith("fintech ") else normalized
        if not project_id or project_id in project_ids or normalized in normalized_names:
            return
        if len(project_ids) >= PROFILE_HIGHLIGHT_LIMIT:
            return
        if family in families and not allow_similar:
            if name not in deferred:
                deferred.append(name)
            return
        project_ids.append(project_id)
        names.append(name)
        normalized_names.add(normalized)
        families.add(family)

    for keywords, project_names in AUTO_PORTFOLIO_RULES:
        if not any(keyword in text for keyword in keywords):
            continue
        for name in project_names:
            add_project(name)

    for name in DEFAULT_PORTFOLIO_ORDER:
        add_project(name)

    if len(project_ids) < PROFILE_HIGHLIGHT_LIMIT:
        for item in payload.get("portfolio_projects", []):
            if item.get("title"):
                add_project(str(item["title"]))

    # Preserve four highlights when the available portfolio has limited diversity.
    for name in deferred:
        add_project(name, allow_similar=True)

    if len(project_ids) != PROFILE_HIGHLIGHT_LIMIT:
        raise ValueError(
            f"Automatic selection requires {PROFILE_HIGHLIGHT_LIMIT} portfolio projects, "
            f"but only {len(project_ids)} are available"
        )
    return [], project_ids, names


def print_review(job: dict, report_path: Path, live: dict) -> None:
    answers = proposal_answers(job, None)
    cover_letter = proposal_text(job, None, strip_answer_section=bool(answers))
    print(f"Job: {job['title']}")
    print(f"URL: {job['url']}")
    print(f"Report: {report_path}")
    print(f"Score: {job['total_score']}/50 ({job['attack_class']}-class)")
    print(f"Recommended bid: {job['recommended_bid']}")
    print(f"Application cost reported by sweep: {job['connects_cost']} Connects")
    print("\nCover letter:\n")
    print(cover_letter)
    if answers:
        print("\nAnswers to your questions:")
        for index, item in enumerate(answers, start=1):
            print(f"\n{index}. {item['question']}\n{item['answer']}")
    print("\nAvailable proposal highlights:")
    print(json.dumps(live["highlights"], indent=2, ensure_ascii=True))
    print("\nNo Upwork write was performed.")


def command_review(args: argparse.Namespace) -> int:
    config, report_path, job = selected_job(args.job_id, args.report)
    answers = proposal_answers(job, None)
    proposal_text(job, None, strip_answer_section=bool(answers))
    live = preflight(args.job_id, str(config["account_org_uid"]), int(config.get("maximum_client_invites", 0)))
    print_review(job, report_path, live)
    return 0


def find_key(payload: object, key: str) -> object | None:
    if isinstance(payload, dict):
        if key in payload:
            return payload[key]
        for value in payload.values():
            found = find_key(value, key)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = find_key(value, key)
            if found is not None:
                return found
    return None


def print_pending(pending: dict) -> None:
    preview = pending["upwork_preview"]
    print(f"Job: {pending['job_title']}")
    print(f"URL: {pending['job_url']}")
    print(f"Bid: ${pending['amount']:,.2f}")
    print(f"Boost bid: {pending['boost_connects'] if pending['boost_connects'] is not None else 'none'}")
    print(f"Attachments: {len(pending['attachments'])}")
    print(f"Certificates: {len(pending['certificate_ids'])}")
    print(f"Portfolio projects: {len(pending['portfolio_project_ids'])}")
    print(f"Connects cost: {find_key(preview, 'connects_cost')}")
    print(f"Connects balance: {find_key(preview, 'connects_balance')}")
    print(f"Tracked month-to-date proposals (base + max boost bids): {tracked_monthly_connects()} Connects")
    print(f"This preview (base + max boost bid): {preview_connects_total(pending) if preview_connects_total(pending) is not None else 'unknown'} Connects")
    print(f"Unmet preferred qualifications: {find_key(preview, 'unmet_preferred_qualifications') or 'none reported'}")
    print(f"Boost details: {json.dumps(find_key(preview, 'boost'), ensure_ascii=True)}")
    print(f"Bid stats: {json.dumps(find_key(preview, 'bid_stats'), ensure_ascii=True)}")
    print("\nCover letter:\n")
    print(pending["cover_letter"])
    if pending["answers"]:
        print("\nAnswers to your questions:")
        for index, item in enumerate(pending["answers"], start=1):
            print(f"\n{index}. {item['question']}\n{item['answer']}")


def command_prepare(args: argparse.Namespace) -> int:
    if PENDING_PATH.exists():
        existing = load_json(PENDING_PATH)
        try:
            validate_pending(existing)
        except ValueError as exc:
            if "stale" not in str(exc).casefold():
                raise
            archived = archive_pending(existing)
            print(f"Archived expired preview for job {existing.get('job_id')}: {archived}")
        else:
            if str(existing.get("job_id")) == str(args.job_id):
                print_pending(existing)
                print("\nReusing the existing unexpired preview. Nothing has been submitted.")
                return 0
            raise ValueError(
                f"A proposal preview for job {existing.get('job_id')} is already pending. "
                "Confirm or discard it first"
            )
    if not args.auto_highlights and not (
        args.certificate_id or args.portfolio_project_id
    ):
        raise ValueError("Every proposal requires four highlights: use --auto-highlights or select four IDs")
    if args.auto_highlights and (
        args.certificate_id or args.portfolio_project_id
    ):
        raise ValueError("Automatic highlights cannot be combined with selected highlight IDs")

    config, report_path, job = selected_job(args.job_id, args.report)
    answers = proposal_answers(job, args.answers_file)
    cover_letter = proposal_text(job, args.proposal_file, strip_answer_section=bool(answers))
    amount = args.amount if args.amount is not None else parse_amount(job["recommended_bid"])
    validate_discounted_bid(job, amount)
    org_uid = str(config["account_org_uid"])
    # Speed first: no separate job/invitation preflight. Upwork's create preview itself reports
    # can_apply and Connects cost, and rejects a job that already has a proposal or invitation.
    live = {"highlights": cached_highlights(org_uid)}
    available_certificates, available_projects = highlight_ids(live["highlights"])
    highlight_names: list[str] = []
    if args.auto_highlights:
        requested_certificates, requested_projects, highlight_names = auto_highlights(
            job, live["highlights"]
        )
    else:
        requested_certificates = list(dict.fromkeys(args.certificate_id or []))
        requested_projects = list(dict.fromkeys(args.portfolio_project_id or []))
    if len(requested_certificates) + len(requested_projects) != PROFILE_HIGHLIGHT_LIMIT:
        raise ValueError(f"Every proposal must include exactly {PROFILE_HIGHLIGHT_LIMIT} profile highlights")
    if not set(requested_certificates).issubset(available_certificates):
        raise ValueError("One or more certificate IDs are not available on the profile")
    if not set(requested_projects).issubset(available_projects):
        raise ValueError("One or more portfolio project IDs are not available on the profile")

    params = {"job_reference": args.job_id, "cover_letter": cover_letter, "charged_amount": amount}
    if answers:
        params["answers"] = answers
    if args.attachment_id:
        params["attachments"] = args.attachment_id
    if requested_certificates:
        params["certificate_ids"] = requested_certificates
    if requested_projects:
        params["portfolio_project_ids"] = requested_projects

    preview = run_bridge([{
        "name": "upwork__manage_proposals",
        "arguments": {"action": "create", "org_uid": org_uid, "params": params},
    }])[0]
    if find_key(preview, "can_apply") is False:
        raise ValueError("Upwork reports that this account cannot apply to the job (check Connects or eligibility)")
    preview_id = find_key(preview, "preview_id")
    if not preview_id:
        raise RuntimeError(f"Upwork did not return a preview_id: {json.dumps(preview, ensure_ascii=True)}")
    pending = {
        "created_at": isoformat(utc_now()),
        "preview_id": str(preview_id),
        "job_id": args.job_id,
        "job_title": job["title"],
        "job_url": job["url"],
        "report": str(report_path),
        "amount": amount,
        "boost_connects": None,
        "cover_letter": cover_letter,
        "answers": answers,
        "attachments": args.attachment_id or [],
        "certificate_ids": requested_certificates,
        "portfolio_project_ids": requested_projects,
        "highlight_names": highlight_names,
        "upwork_preview": preview,
    }
    write_json_atomic(PENDING_PATH, pending)
    print_pending(pending)
    print("\nPreview saved. Nothing has been submitted.")
    print("Run `upwork-proposal set-boost N` if the preview supports boosting, or")
    print("run `upwork-proposal confirm` within 10 minutes to submit without a boost.")
    return 0


def command_set_boost(args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        raise ValueError("No proposal preview is pending")
    pending = load_json(PENDING_PATH)
    validate_pending(pending)
    boost = find_key(pending["upwork_preview"], "boost")
    if not isinstance(boost, dict):
        raise ValueError("The preview did not return boost availability; do not guess a bid")
    if boost.get("available") is False:
        raise ValueError(f"Boosting is unavailable: {boost.get('reason', 'Upwork gave no reason')}")
    maximum = boost.get("max_boost_connects")
    if maximum is not None and args.connects > int(maximum):
        raise ValueError(f"Boost exceeds Upwork's maximum of {maximum} Connects")

    params = {
        "job_reference": pending["job_id"],
        "cover_letter": pending["cover_letter"],
        "charged_amount": pending["amount"],
        "boost_connects": args.connects,
    }
    if pending["answers"]:
        params["answers"] = pending["answers"]
    if pending["attachments"]:
        params["attachments"] = pending["attachments"]
    if pending["certificate_ids"]:
        params["certificate_ids"] = pending["certificate_ids"]
    if pending["portfolio_project_ids"]:
        params["portfolio_project_ids"] = pending["portfolio_project_ids"]

    org_uid = str(load_json(CONFIG_PATH)["account_org_uid"])
    preview = run_bridge([{
        "name": "upwork__manage_proposals",
        "arguments": {"action": "create", "org_uid": org_uid, "params": params},
    }])[0]
    preview_id = find_key(preview, "preview_id")
    if not preview_id:
        raise RuntimeError("Upwork did not return a preview_id for the boosted proposal")
    pending.update({
        "created_at": isoformat(utc_now()),
        "preview_id": str(preview_id),
        "boost_connects": args.connects,
        "upwork_preview": preview,
    })
    write_json_atomic(PENDING_PATH, pending)
    print_pending(pending)
    print("\nBoosted preview replaced the prior preview. Nothing has been submitted.")
    print("Run `upwork-proposal confirm` within 10 minutes to review and confirm it.")
    return 0


def command_set_amount(args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        raise ValueError("No proposal preview is pending")
    pending = load_json(PENDING_PATH)
    validate_pending(pending)
    config, _, job = selected_job(pending["job_id"], pending["report"])
    validate_discounted_bid(job, args.amount, allow_ceiling=True)
    params = {
        "job_reference": pending["job_id"],
        "cover_letter": pending["cover_letter"],
        "charged_amount": args.amount,
    }
    if pending.get("boost_connects"):
        params["boost_connects"] = pending["boost_connects"]
    for source, target in (("answers", "answers"), ("attachments", "attachments"),
                           ("certificate_ids", "certificate_ids"),
                           ("portfolio_project_ids", "portfolio_project_ids")):
        if pending.get(source):
            params[target] = pending[source]
    preview = run_bridge([{
        "name": "upwork__manage_proposals",
        "arguments": {"action": "create", "org_uid": str(config["account_org_uid"]), "params": params},
    }])[0]
    preview_id = find_key(preview, "preview_id")
    if not preview_id:
        raise RuntimeError("Upwork did not return a preview_id for the edited bid")
    pending.update({
        "created_at": isoformat(utc_now()),
        "preview_id": str(preview_id),
        "amount": args.amount,
        "upwork_preview": preview,
    })
    pending.pop("slack_approval", None)
    write_json_atomic(PENDING_PATH, pending)
    print_pending(pending)
    print("Edited bid created a new preview. Nothing has been submitted.")
    return 0


def validate_pending(pending: dict, now: dt.datetime | None = None) -> None:
    required = ("created_at", "preview_id", "job_id", "job_title", "amount", "cover_letter", "upwork_preview")
    missing = [key for key in required if not pending.get(key)]
    if missing:
        raise ValueError(f"Pending preview is incomplete: {', '.join(missing)}")
    current = now or utc_now()
    age = current - parse_timestamp(pending["created_at"])
    if age < dt.timedelta(0) or age >= PREVIEW_MAX_AGE:
        raise ValueError("Pending proposal preview is stale. Discard it and prepare a new preview")
    expires_at = find_key(pending.get("upwork_preview", {}), "expires_at")
    if expires_at and current >= parse_timestamp(str(expires_at)):
        raise ValueError("Pending proposal preview is stale. Discard it and prepare a new preview")


def archive_pending(pending: dict) -> Path:
    EXPIRED_PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    created = str(pending.get("created_at", "unknown")).replace(":", "").replace("/", "-")
    job_id = str(pending.get("job_id", "unknown"))
    destination = EXPIRED_PREVIEWS_DIR / f"{created}-{job_id}.json"
    suffix = 1
    while destination.exists():
        destination = EXPIRED_PREVIEWS_DIR / f"{created}-{job_id}-{suffix}.json"
        suffix += 1
    PENDING_PATH.replace(destination)
    return destination


def require_interactive_confirmation(stdin_is_tty: bool, phrase: str) -> None:
    if not stdin_is_tty:
        raise ValueError("Confirmation requires an interactive terminal; piped or scheduled approval is refused")
    if phrase != "I CONFIRM":
        raise ValueError("Proposal not submitted because the confirmation phrase did not match")


def submit_pending(pending: dict, approval_source: str) -> Path:
    org_uid = str(load_json(CONFIG_PATH)["account_org_uid"])
    result = run_bridge([{
        "name": "upwork__confirm_draft",
        "approval_phrase": "I CONFIRM",
        "arguments": {
            "action": "confirm",
            "org_uid": org_uid,
            "params": {"type": "proposal", "preview_id": pending["preview_id"]},
        },
    }])[0]
    receipt = {
        **pending,
        "submitted_at": isoformat(utc_now()),
        "approval_source": approval_source,
        "confirmation_result": result,
    }
    RECEIPTS_DIR.mkdir(parents=True, exist_ok=True)
    receipt_path = RECEIPTS_DIR / f"{receipt['submitted_at'].replace(':', '')}-{pending['job_id']}.json"
    write_json_atomic(receipt_path, receipt)
    PENDING_PATH.unlink()
    try:
        verification = run_bridge([
            {
                "name": "upwork__list_freelancer_proposals",
                "arguments": {
                    "action": "list",
                    "org_uid": org_uid,
                    "params": {"status": "Pending", "sort_order": "DESC", "limit": 10},
                },
            },
            {
                "name": "upwork__list_freelancer_proposals",
                "arguments": {
                    "action": "list",
                    "org_uid": org_uid,
                    "params": {"status": "Accepted", "sort_order": "DESC", "limit": 10},
                },
            },
        ])
        receipt["verification"] = verification
        receipt["job_found_in_verification"] = any(
            contains_job_reference(item, pending["job_id"]) for item in verification
        )
    except Exception as exc:
        receipt["verification_error"] = str(exc)
    write_json_atomic(receipt_path, receipt)
    print(f"Proposal confirmation sent. Receipt: {receipt_path}")
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return receipt_path


def command_confirm(_args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        raise ValueError("No proposal preview is pending")
    pending = load_json(PENDING_PATH)
    validate_pending(pending)
    print_pending(pending)
    print("\nThis will submit the proposal and spend the Connects shown above.")
    if not sys.stdin.isatty():
        raise ValueError("Confirmation requires an interactive terminal; piped or scheduled approval is refused")
    phrase = input("Type I CONFIRM to submit this exact proposal: ").strip()
    require_interactive_confirmation(sys.stdin.isatty(), phrase)
    submit_pending(pending, "interactive-terminal")
    return 0


def validate_slack_approval(pending: dict, args: argparse.Namespace) -> None:
    approval = pending.get("slack_approval")
    if not isinstance(approval, dict):
        raise ValueError("Pending preview has no Slack approval token")
    expected = {
        "token": args.token,
        "user_id": args.user_id,
        "channel_id": args.channel_id,
        "preview_id": args.preview_id,
    }
    for key, value in expected.items():
        if str(approval.get(key, "")) != str(value) or not value:
            raise ValueError(f"Slack approval {key} does not match the pending preview")
    if str(pending.get("preview_id")) != str(args.preview_id):
        raise ValueError("Slack approval references a replaced proposal preview")


def command_confirm_slack(args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        raise ValueError("No proposal preview is pending")
    pending = load_json(PENDING_PATH)
    validate_pending(pending)
    validate_slack_approval(pending, args)
    submit_pending(pending, f"slack:{args.user_id}:{args.channel_id}")
    return 0


def command_discard(_args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        print("No proposal preview is pending.")
        return 0
    pending = load_json(PENDING_PATH)
    PENDING_PATH.unlink()
    print(f"Discarded local preview {pending.get('preview_id')} for job {pending.get('job_id')}. Nothing was submitted.")
    return 0


def command_cleanup_stale(_args: argparse.Namespace) -> int:
    if not PENDING_PATH.exists():
        print("No proposal preview is pending.")
        return 0
    pending = load_json(PENDING_PATH)
    try:
        validate_pending(pending)
    except ValueError as exc:
        if "stale" not in str(exc).casefold():
            raise
        archived = archive_pending(pending)
        print(f"Archived expired preview for job {pending.get('job_id')}: {archived}")
        print("Nothing was submitted.")
        return 0
    print(f"Preview for job {pending.get('job_id')} is still valid and was not changed.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    review = subparsers.add_parser("review", help="run live checks and show the saved application")
    review.add_argument("job_id")
    review.add_argument("--report")
    review.set_defaults(handler=command_review)

    prepare = subparsers.add_parser("prepare", help="create and save an Upwork proposal preview")
    prepare.add_argument("job_id")
    prepare.add_argument("--report")
    prepare.add_argument("--proposal-file")
    prepare.add_argument("--answers-file")
    prepare.add_argument("--amount", type=float)
    attachment_group = prepare.add_mutually_exclusive_group(required=True)
    attachment_group.add_argument("--no-attachments", action="store_true")
    attachment_group.add_argument("--attachment-id", action="append")
    prepare.add_argument("--auto-highlights", action="store_true")
    prepare.add_argument("--certificate-id", action="append")
    prepare.add_argument("--portfolio-project-id", action="append")
    prepare.set_defaults(handler=command_prepare)

    set_boost = subparsers.add_parser("set-boost", help="replace the pending preview with an approved boost bid")
    set_boost.add_argument("connects", type=int)
    set_boost.set_defaults(handler=command_set_boost)

    set_amount = subparsers.add_parser("set-amount", help="replace the pending preview with an explicitly edited bid")
    set_amount.add_argument("amount", type=float)
    set_amount.set_defaults(handler=command_set_amount)

    confirm = subparsers.add_parser("confirm", help="interactively submit the saved preview")
    confirm.set_defaults(handler=command_confirm)
    confirm_slack = subparsers.add_parser("confirm-slack", help=argparse.SUPPRESS)
    confirm_slack.add_argument("--token", required=True)
    confirm_slack.add_argument("--user-id", required=True)
    confirm_slack.add_argument("--channel-id", required=True)
    confirm_slack.add_argument("--preview-id", required=True)
    confirm_slack.set_defaults(handler=command_confirm_slack)
    discard = subparsers.add_parser("discard", help="discard the saved local preview")
    discard.set_defaults(handler=command_discard)
    cleanup = subparsers.add_parser("cleanup-stale", help="archive an expired local preview")
    cleanup.set_defaults(handler=command_cleanup_stale)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if getattr(args, "connects", None) is not None and args.connects < 1:
        raise ValueError("Boost Connects must be at least 1")
    if getattr(args, "amount", None) is not None and args.amount <= 0:
        raise ValueError("--amount must be greater than zero")
    return args.handler(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        print(f"Proposal workflow stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
