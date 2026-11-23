#!/usr/bin/env python3
"""Manual, local-only Upwork search and proposal experiment tracker.

No Upwork or Slack requests are made. Enter only counts and your own proposal
outcomes observed in the Upwork UI. The default state is git-ignored.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "automations/upwork/runtime/research-program.json"
LANES = {
    "handoff": '("Retell" OR "Vapi" OR "Twilio") AND (CRM OR booking OR calendar OR webhook)',
    "documents": '(OCR OR "document extraction" OR "document AI") AND (review OR citations OR validation OR intake)',
    "rescue": '("existing app" OR "existing codebase" OR "production readiness" OR "security audit") AND (Supabase OR Next.js OR React OR API)',
    "operations": '(n8n OR Make.com OR HubSpot OR GoHighLevel) AND (integration OR workflow OR CRM OR webhook)',
}
OUTCOMES = ("yes", "no", "unknown")


def empty_state() -> dict:
    return {"version": 1, "searches": [], "proposals": [], "profiles": []}


def read_state(path: Path) -> dict:
    if not path.exists():
        return empty_state()
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("version") != 1 or not all(
        isinstance(state.get(key), list) for key in ("searches", "proposals", "profiles")
    ):
        raise ValueError("Unsupported or malformed research-program state")
    return state


def write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def date_value(value: str) -> str:
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use YYYY-MM-DD") from exc


def nonnegative(value: str) -> int:
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return result


def count_outcomes(proposals: list[dict], field: str) -> str:
    yes = sum(item.get(field) == "yes" for item in proposals)
    known = sum(item.get(field) in ("yes", "no") for item in proposals)
    return f"{yes}/{known} known ({len(proposals) - known} unknown)"


def report(state: dict, month: str, today: dt.date) -> str:
    searches = [item for item in state["searches"] if item["date"].startswith(month)]
    proposals = [item for item in state["proposals"] if item["date"].startswith(month)]
    profiles = [item for item in state["profiles"] if item["date"].startswith(month)]
    lines = [f"Upwork manual program: {month}", "", "Search yield (manual observations, not unique marketplace volume):"]
    for lane in LANES:
        rows = [item for item in searches if item["lane"] == lane]
        lines.append(
            f"- {lane}: {len(rows)} checks, {sum(item['results'] for item in rows)} results, "
            f"{sum(item['relevant'] for item in rows)} relevant, "
            f"{sum(item['viable'] for item in rows)} viable"
        )
    base = sum(item["connects"] for item in proposals)
    boost = sum(item["boost_connects"] for item in proposals)
    lines.extend(["", f"Recorded proposals: {len(proposals)}; Connects committed: {base + boost} "
                  f"(base {base}, boost bids {boost}). Monthly planning ceiling: 1,500."])
    for field in ("viewed", "replied", "interviewed", "hired"):
        lines.append(f"- Personally {field}: {count_outcomes(proposals, field)}")
    lines.append("Outcomes by opening variant:")
    for variant in ("current", "outcome-led", "bounded-first"):
        rows = [item for item in proposals if item["variant"] == variant]
        if rows:
            lines.append(f"- {variant}: {len(rows)} sent; views {count_outcomes(rows, 'viewed')}; "
                         f"replies {count_outcomes(rows, 'replied')}")
    due = []
    for item in proposals:
        age = (today - dt.date.fromisoformat(item["date"])).days
        if age >= 2 and any(item.get(field) == "unknown" for field in ("viewed", "replied")):
            due.append(item["id"])
    lines.append(f"Outcome checks due (2+ calendar days, still unknown): {', '.join(due) if due else 'none'}")
    lines.append(f"Profile snapshots recorded: {len(profiles)}")
    if profiles:
        latest = sorted(profiles, key=lambda item: item["date"])[-1]
        def shown(field: str) -> str:
            value = latest.get(field)
            return str(value) if value is not None else "unknown"
        lines.append(f"Latest profile ({latest['date']}, {latest['version']}): "
                     f"views {shown('views')}, invites {shown('invites')}, "
                     f"boosted impressions {shown('impressions')}, clicks {shown('clicks')}")
    lines.append("Unknown means not observed, never zero. Do not treat these small cohorts as causal proof.")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="local JSON state path")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("searches", help="show manual Upwork search hypotheses")
    search = commands.add_parser("record-search", help="record one manual search check")
    search.add_argument("--date", required=True, type=date_value)
    search.add_argument("--lane", required=True, choices=LANES)
    search.add_argument("--results", required=True, type=nonnegative)
    search.add_argument("--relevant", required=True, type=nonnegative)
    search.add_argument("--viable", required=True, type=nonnegative)
    proposal = commands.add_parser("record-proposal", help="record your own submitted proposal")
    proposal.add_argument("--id", required=True, help="local non-sensitive ID, not client name")
    proposal.add_argument("--date", required=True, type=date_value)
    proposal.add_argument("--lane", required=True, choices=LANES)
    proposal.add_argument("--variant", required=True, choices=("current", "outcome-led", "bounded-first"))
    proposal.add_argument("--connects", required=True, type=nonnegative)
    proposal.add_argument("--boost-connects", type=nonnegative, default=0)
    outcome = commands.add_parser("record-outcome", help="update personal proposal results")
    outcome.add_argument("--id", required=True)
    for field in ("viewed", "replied", "interviewed", "hired"):
        outcome.add_argument("--" + field, choices=OUTCOMES)
    profile = commands.add_parser("record-profile", help="record a manual Upwork Stats snapshot")
    profile.add_argument("--date", required=True, type=date_value)
    profile.add_argument("--version", required=True, help="local profile copy version label")
    for field in ("views", "invites", "impressions", "clicks"):
        profile.add_argument("--" + field, type=nonnegative)
    summary = commands.add_parser("report", help="show measured funnel and due checks")
    summary.add_argument("--month", default=dt.date.today().strftime("%Y-%m"))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "searches":
        for lane, query in LANES.items():
            print(f"{lane}: {query}")
        return 0
    try:
        state = read_state(args.data)
        if args.command == "record-search":
            if not args.viable <= args.relevant <= args.results:
                parser.error("require viable <= relevant <= results")
            state["searches"].append({key: getattr(args, key) for key in
                                      ("date", "lane", "results", "relevant", "viable")})
        elif args.command == "record-proposal":
            if any(item["id"] == args.id for item in state["proposals"]):
                parser.error("proposal ID already exists")
            row = {key: getattr(args, key) for key in
                   ("id", "date", "lane", "variant", "connects", "boost_connects")}
            row.update({field: "unknown" for field in ("viewed", "replied", "interviewed", "hired")})
            state["proposals"].append(row)
        elif args.command == "record-outcome":
            row = next((item for item in state["proposals"] if item["id"] == args.id), None)
            if row is None:
                parser.error("proposal ID not found")
            for field in ("viewed", "replied", "interviewed", "hired"):
                if getattr(args, field) is not None:
                    row[field] = getattr(args, field)
        elif args.command == "record-profile":
            state["profiles"].append({key: getattr(args, key) for key in
                                      ("date", "version", "views", "invites", "impressions", "clicks")})
        elif args.command == "report":
            dt.date.fromisoformat(args.month + "-01")
            print(report(state, args.month, dt.date.today()))
            return 0
        write_state(args.data, state)
        print(f"Recorded locally in {args.data}")
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
