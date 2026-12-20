"""
One-shot mining pipeline runner for the GitHub Actions cron.

There is no always-on worker or Redis in this setup. Celery is forced into
EAGER mode here (task_always_eager + a memory:// broker/backend) so every
task -- and any `.delay()` call a task makes internally, e.g. clustering's
`push_clusters_to_notion.delay()` -- executes inline, synchronously, in this
process. Nothing here ever opens a connection to a broker.

Usage:
    uv run python scripts/run_pipeline.py            # regular (default)
    uv run python scripts/run_pipeline.py regular     # ingestion -> processing -> clustering (+ daily alerts)
    uv run python scripts/run_pipeline.py weekly       # regular + weekly digest
    uv run python scripts/run_pipeline.py purge-mock-dry-run  # count fabricated posts
    uv run python scripts/run_pipeline.py purge-mock   # delete fabricated posts, then recluster
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import UTC, datetime

# Running `python scripts/run_pipeline.py` puts scripts/ on sys.path[0], not the
# repo root, so the `apps`/`packages` workspace packages are not importable.
# Prepend the repo root (parent of scripts/) so imports resolve regardless of CWD.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("run_pipeline")

# DATABASE_URL normalization for asyncpg (Neon sslmode/channel_binding) is
# handled once at the engine-build site in packages.core.database, so the raw
# env value is passed through untouched here.
from apps.worker.celery_app import celery_app  # noqa: E402

# One-shot cron run, not a long-lived worker: force eager execution so tasks
# (and any `.delay()`/`.apply_async()` calls they make internally) run
# in-process with no broker involved at all.
celery_app.conf.update(
    task_always_eager=True,
    task_eager_propagates=True,
    broker_url="memory://",
    result_backend="cache+memory://",
)

from apps.worker.tasks.clustering import recluster_all, run_clustering  # noqa: E402
from apps.worker.tasks.ingestion import run_ingestion_cycle  # noqa: E402
from apps.worker.tasks.processing import process_raw_posts  # noqa: E402
from apps.worker.tasks.purge_mock import purge_mock_posts  # noqa: E402
from apps.worker.tasks.saved_search_alerts import (  # noqa: E402
    send_daily_saved_search_alerts,
)
from apps.worker.tasks.weekly_digest import generate_weekly_digest  # noqa: E402


def _run_step(name: str, func) -> dict:
    logger.info("=== %s: starting ===", name)
    result = func()
    logger.info("=== %s: complete === result=%s", name, result)
    return result


# A run that adds nothing is normal; a whole day of runs adding nothing means a
# source broke or every feed went stale (the 2026-12-20 runs fetched 53 posts,
# all duplicates). Fail the workflow so GitHub's failure email says so.
STALE_AFTER_HOURS = 24


def write_step_summary(stats: dict) -> None:
    """Per-source counts on the Actions run page, when running in Actions."""
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["| Source | Fetched | New |", "| --- | --- | --- |"]
    for name, row in (stats.get("by_source") or {}).items():
        lines.append(f"| {name} | {row['fetched']} | {row['new']} |")
    lines.append(f"| **Total** | {stats.get('fetched', 0)} | {stats.get('new', 0)} |")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("### Ingestion\n\n" + "\n".join(lines) + "\n")


def hours_since_last_new_post() -> float | None:
    """Hours since the newest saved post was fetched; None when there are none."""
    from sqlalchemy import func, select

    from packages.core.database import AsyncSessionLocal
    from packages.core.models import RawPost

    async def _query():
        async with AsyncSessionLocal() as session:
            return (
                await session.execute(select(func.max(RawPost.fetched_at)))
            ).scalar()

    latest = asyncio.run(_query())
    if latest is None:
        return None
    return (datetime.now(UTC) - latest).total_seconds() / 3600


def run_regular() -> None:
    """ingestion -> processing -> clustering, then daily saved-search alerts."""
    write_step_summary(_run_step("ingestion", run_ingestion_cycle) or {})
    _run_step("processing", process_raw_posts)
    _run_step("clustering", run_clustering)
    _run_step("saved_search_alerts_daily", send_daily_saved_search_alerts)


def run_weekly() -> None:
    """Everything in `regular`, plus the weekly idea digest."""
    run_regular()
    _run_step("weekly_digest", generate_weekly_digest)


def run_purge_mock(apply: bool) -> None:
    """Delete fabricated posts (dry run unless apply) and rebuild clusters."""
    _run_step("purge_mock", lambda: purge_mock_posts(apply=apply))
    if apply:
        _run_step("recluster_all", recluster_all)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the app-idea-miner mining pipeline once, synchronously."
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="regular",
        choices=["regular", "weekly", "purge-mock-dry-run", "purge-mock"],
        help=(
            "'regular' (ingestion -> processing -> clustering + daily alerts, "
            "default), 'weekly' (regular + weekly digest), or "
            "'purge-mock-dry-run' / 'purge-mock' (count / delete fabricated posts)."
        ),
    )
    args = parser.parse_args()

    logger.info("Starting pipeline run: mode=%s", args.mode)

    try:
        if args.mode == "weekly":
            run_weekly()
        elif args.mode == "purge-mock-dry-run":
            run_purge_mock(apply=False)
        elif args.mode == "purge-mock":
            run_purge_mock(apply=True)
        else:
            run_regular()
    except Exception:
        logger.exception("Pipeline run failed: mode=%s", args.mode)
        return 1

    if args.mode in ("regular", "weekly"):
        hours = hours_since_last_new_post()
        if hours is None or hours > STALE_AFTER_HOURS:
            logger.error(
                "No new posts saved in %s hours (limit %s): a source is broken "
                "or every feed is stale. Check the per-source counts above.",
                "any" if hours is None else f"{hours:.0f}",
                STALE_AFTER_HOURS,
            )
            return 2

    logger.info("Pipeline run complete: mode=%s", args.mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
