#!/usr/bin/env python3
"""Run a user-triggered Upwork search, evaluation, draft, and Slack alert workflow."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import logging
from pathlib import Path
import sys

try:
    from .run_sweep import (
        CONFIG_PATH,
        LOCK_PATH,
        REPO_ROOT,
        REPORTS_DIR,
        RUNTIME_DIR,
        STATE_PATH,
        apply_application_quality_policy,
        collect_marketplace_snapshot,
        enrich_client_evidence,
        enrich_location_evidence,
        format_slack_blocks,
        get_slack_bot_config,
        get_slack_webhook,
        isoformat,
        load_json,
        post_to_slack,
        post_to_slack_bot,
        render_prompt,
        run_evaluator,
        save_report,
        saved_search_queries,
        utc_now,
        validate_report,
        unseen_jobs,
        write_json_atomic,
    )
except ImportError:  # Direct execution from this directory.
    from run_sweep import (
        CONFIG_PATH,
        LOCK_PATH,
        REPO_ROOT,
        REPORTS_DIR,
        RUNTIME_DIR,
        STATE_PATH,
        apply_application_quality_policy,
        collect_marketplace_snapshot,
        enrich_client_evidence,
        enrich_location_evidence,
        format_slack_blocks,
        get_slack_bot_config,
        get_slack_webhook,
        isoformat,
        load_json,
        post_to_slack,
        post_to_slack_bot,
        render_prompt,
        run_evaluator,
        save_report,
        saved_search_queries,
        utc_now,
        validate_report,
        unseen_jobs,
        write_json_atomic,
    )


RETENTION_DAYS = 30


def choose_searches(search_ids: list[str] | None, all_searches: bool) -> list[dict[str, str]]:
    available = saved_search_queries()
    if all_searches:
        return available
    wanted = list(dict.fromkeys(search_ids or []))
    return [search for search in available if search["id"] in wanted]


def prune_reports(now: dt.datetime, retention_days: int = RETENTION_DAYS) -> int:
    cutoff = now.timestamp() - retention_days * 86400
    removed = 0
    for path in REPORTS_DIR.glob("*.json"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            continue
    return removed


def run_workflow(args: argparse.Namespace) -> dict:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    maximum_hours = int(config["maximum_manual_lookback_seconds"]) / 3600
    if args.lookback_hours <= 0 or args.lookback_hours > maximum_hours:
        raise ValueError(f"lookback must be greater than zero and no more than {maximum_hours:g} hours")

    searches = choose_searches(args.search, args.all)
    if not searches:
        raise ValueError("select at least one saved search with --search or use --all")

    now = utc_now()
    cutoff = now - dt.timedelta(hours=args.lookback_hours)
    run_config = {
        **config,
        "expected_searches_per_run": len(searches),
        "maximum_alerts_per_run": min(int(config["maximum_alerts_per_run"]), 10),
        "search_scope": ", ".join(
            f"saved search {search['id']} ({search['name']})" for search in searches
        ),
    }

    snapshot_path = RUNTIME_DIR / "last-snapshot.json"
    if getattr(args, "reuse_snapshot", False):
        if not args.dry_run:
            raise ValueError("--reuse-snapshot is only allowed with --dry-run")
        if not snapshot_path.exists():
            raise ValueError("no saved snapshot; run once without --reuse-snapshot first")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        cutoff = dt.datetime.fromisoformat(snapshot["cutoff"].replace("Z", "+00:00"))
    else:
        snapshot = collect_marketplace_snapshot(run_config, cutoff, searches)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    prompt = render_prompt(run_config, cutoff, now, snapshot)
    report = run_evaluator(run_config, prompt)
    enrich_location_evidence(report, snapshot)
    enrich_client_evidence(report, snapshot, run_config, now)
    apply_application_quality_policy(report, run_config, snapshot)
    validate_report(report, run_config, snapshot)
    report_path = save_report(report, now)
    prune_reports(now)

    state = load_json(STATE_PATH, {"notified_job_ids": []})
    alerts = unseen_jobs(report, state)
    if not args.dry_run:
        bot_config = get_slack_bot_config()
        webhook = get_slack_webhook()
        if alerts and not bot_config and not webhook:
            raise RuntimeError("qualified jobs were found, but Slack is not configured")
        for job in alerts:
            if bot_config:
                post_to_slack_bot(
                    *bot_config,
                    f"Upwork opportunity: {job['title']}",
                    format_slack_blocks(job, bool(config.get("alerts_only"))),
                )
            else:
                post_to_slack(webhook, f"Upwork opportunity: {job['title']}\n{job['url']}")
        notified = [*state.get("notified_job_ids", []), *(job["job_id"] for job in alerts)]
        write_json_atomic(STATE_PATH, {
            **state,
            "last_completed_at": isoformat(now),
            "notified_job_ids": list(dict.fromkeys(notified))[-1000:],
            "last_report": str(report_path.relative_to(REPO_ROOT)),
            "last_qualified_count": len(report.get("qualified_jobs", [])),
            "last_new_alert_count": len(alerts),
        })

    return {
        "run_at": isoformat(now),
        "searches": [search["id"] for search in searches],
        "report": str(report_path),
        "jobs_reviewed": int(report.get("unique_jobs_reviewed", 0)),
        "qualified": len(report.get("qualified_jobs", [])),
        "new_alerts": len(alerts),
        "review": len(report.get("review_jobs", [])),
        "slack_alerts": 0 if args.dry_run else len(alerts),
        "scheduled": False,
        "submitted": False,
    }


def parser() -> argparse.ArgumentParser:
    available = saved_search_queries()
    value = argparse.ArgumentParser(description=__doc__)
    selector = value.add_mutually_exclusive_group(required=True)
    selector.add_argument(
        "--search",
        action="append",
        choices=[item["id"] for item in available],
        help="saved search ID; repeat to run multiple explicitly selected lanes",
    )
    selector.add_argument("--all", action="store_true", help="run all nine saved searches once")
    value.add_argument("--lookback-hours", type=float, default=12, help="lookback window (default 12; max 12)")
    value.add_argument("--dry-run", action="store_true", help="evaluate and save locally without Slack alerts")
    value.add_argument(
        "--reuse-snapshot",
        action="store_true",
        help="dry-run only: re-evaluate the last saved marketplace snapshot without searching again",
    )
    return value


def main() -> int:
    args = parser().parse_args()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        with LOCK_PATH.open("w", encoding="utf-8") as lock_handle:
            try:
                fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("another Upwork run is already active") from exc
            result = run_workflow(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"On-demand Upwork run failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
