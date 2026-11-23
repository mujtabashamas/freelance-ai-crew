#!/usr/bin/env python3
"""Run one explicitly requested Upwork MCP search and print results without saving them."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

try:
    from .run_sweep import CONFIG_PATH, UPWORK_CLIENT_PATH, WORKSPACE, saved_search_queries
except ImportError:  # Direct execution from the automation directory.
    from run_sweep import CONFIG_PATH, UPWORK_CLIENT_PATH, WORKSPACE, saved_search_queries


AUTOMATION_DIR = Path(__file__).resolve().parent
DEFAULT_LIMIT = 10
MAX_LIMIT = 10


def search_options() -> list[dict[str, str]]:
    return saved_search_queries()


def build_request(query: str, org_uid: str, limit: int) -> dict:
    return {
        "action": "batch",
        "calls": [
            {
                "name": "upwork__find_jobs",
                "arguments": {
                    "action": "search",
                    "org_uid": str(org_uid),
                    "params": {
                        "query": query,
                        "sort": "recency",
                        "verified_payment_only": True,
                        "limit": limit,
                    },
                },
            }
        ],
    }


def parse_result(payload: dict) -> dict:
    results = payload.get("results", [])
    if not results:
        raise RuntimeError("Upwork returned no search response")
    result = results[0]
    if result.get("isError"):
        raise RuntimeError("Upwork MCP returned a search error")
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for item in result.get("content", []):
        if item.get("type") == "text":
            try:
                value = json.loads(item["text"])
            except (KeyError, json.JSONDecodeError) as exc:
                raise RuntimeError("Upwork MCP returned an unreadable search response") from exc
            if isinstance(value, dict):
                return value
    raise RuntimeError("Upwork MCP returned an unreadable search response")


def call_upwork(query: str, org_uid: str, limit: int) -> dict:
    request = build_request(query, org_uid, limit)
    try:
        process = subprocess.run(
            ["node", str(UPWORK_CLIENT_PATH)],
            cwd=WORKSPACE,
            input=json.dumps(request),
            text=True,
            capture_output=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Could not reach Upwork MCP; check that Node and Upwork OAuth are ready") from exc
    if process.returncode != 0:
        raise RuntimeError("Upwork MCP search failed; check that Upwork OAuth is connected")
    try:
        payload = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Upwork MCP returned an invalid response") from exc
    return parse_result(payload)


def format_job(job: dict, number: int) -> str:
    client = job.get("client") if isinstance(job.get("client"), dict) else {}
    title = str(job.get("title") or "Untitled posting").strip()
    job_id = job.get("id") or job.get("job_id") or "not provided"
    url = job.get("url") or job.get("job_url") or "not provided"
    published = job.get("published_date") or job.get("created_date") or "not provided"
    budget = job.get("budget_summary") or job.get("budget") or job.get("hourly_rate") or "not provided"
    proposals = job.get("proposal_count")
    country = client.get("country") or job.get("client_country") or "not provided"
    snippet = str(job.get("description_snippet") or job.get("description") or "").strip()
    if len(snippet) > 600:
        snippet = snippet[:597].rstrip() + "..."
    lines = [
        f"{number}. {title}",
        f"   Job ID: {job_id} | Posted: {published} | Budget: {budget}",
        f"   Client country: {country} | Proposals: {proposals if proposals is not None else 'not provided'}",
        f"   URL: {url}",
    ]
    if snippet:
        lines.append(f"   Brief: {snippet}")
    return "\n".join(lines)


def main() -> int:
    searches = search_options()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--search",
        required=True,
        choices=[item["id"] for item in searches],
        help="run exactly one saved Upwork search by its two-digit ID",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="results to show (1–10; default 10)")
    args = parser.parse_args()
    if not 1 <= args.limit <= MAX_LIMIT:
        parser.error("--limit must be between 1 and 10")

    selected = next(item for item in searches if item["id"] == args.search)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    try:
        response = call_upwork(selected["query"], config["account_org_uid"], args.limit)
    except RuntimeError as exc:
        print(f"Manual Upwork search failed: {exc}", file=sys.stderr)
        return 1

    jobs = response.get("jobs", [])
    print(f"{selected['id']} — {selected['name']} | {len(jobs)} result(s), newest first")
    if not jobs:
        print("No results returned for this search.")
        return 0
    print("\n\n".join(format_job(job, index) for index, job in enumerate(jobs, 1)))
    print("\nResults were displayed only; nothing was saved, sent to Slack, scored, or submitted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
