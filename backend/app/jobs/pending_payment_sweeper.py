"""Entrypoint for the pending payment sweeper job.

Designed to be invoked by an external scheduler (k8s CronJob, EventBridge
Schedule → ECS RunTask, systemd timer, or plain crontab — anything that can
run a container or Python module on an interval).

Usage:
    uv run python -m app.jobs.pending_payment_sweeper [--dry-run]

Dry run (``--dry-run`` or ``PENDING_SWEEP_DRY_RUN=true``): fetches every
candidate's SimpleFi status and logs the action a real run would take
(``sweeper: dry_run payment=... provider_status=... action=would_...``)
without writing to the database or sending anything.  It runs even when
``PENDING_SWEEP_ENABLED=false`` so a sweep can be previewed before enabling it.

Exit codes:
    0 — sweep completed (possibly a no-op when PENDING_SWEEP_ENABLED=false
        or the advisory lock was held by a concurrent instance)
    1 — sweep completed but at least one candidate raised an unexpected error;
        check logs for detail

Recommended interval: every 5 minutes.  The staleness threshold defaults to
20 minutes (``PENDING_SWEEP_STALE_MINUTES``), so two to three runs see a
candidate before the provider's own expiry window closes.

Design reference: ADR-5 (pending-payment-hold-release).
"""

import argparse
import asyncio
import sys

from loguru import logger
from sqlmodel import Session

from app.core.config import settings
from app.core.db import engine
from app.services.background_tasks import drain
from app.services.pending_payment_sweeper import sweep_pending_payments

# Outbound webhooks can make three attempts with capped Retry-After waits.
BACKGROUND_DRAIN_TIMEOUT_SECONDS = 60.0


async def _sweep_and_drain(db: Session, *, dry_run: bool) -> dict:
    try:
        return await sweep_pending_payments(
            db,
            threshold_minutes=settings.PENDING_SWEEP_STALE_MINUTES,
            batch_size=settings.PENDING_SWEEP_BATCH_SIZE,
            dry_run=dry_run,
        )
    finally:
        # asyncio.run cancels pending notification tasks when the sweep returns.
        await drain(BACKGROUND_DRAIN_TIMEOUT_SECONDS)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="app.jobs.pending_payment_sweeper")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="log what the sweep would do without writing anything",
    )
    return parser.parse_args(argv or [])


def main(argv: list[str] | None = None) -> int:
    dry_run = _parse_args(argv).dry_run or settings.PENDING_SWEEP_DRY_RUN
    if not dry_run and not settings.PENDING_SWEEP_ENABLED:
        logger.info(
            "sweeper: PENDING_SWEEP_ENABLED=false; job exiting without processing"
        )
        return 0

    with Session(engine) as db:
        summary = asyncio.run(_sweep_and_drain(db, dry_run=dry_run))

    logger.info("sweeper: job finished summary={}", summary)
    return 1 if summary.get("failures") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
