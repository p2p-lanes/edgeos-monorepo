"""Entrypoint for the optional popup ended-transition job.

Optional: nothing depends on it running. A popup counts as ended as soon as
its last day is over in its own timezone, computed at read time (see
``app.api.popup.status``). This job only persists that derived value as
``status = ended`` for reporting and data consumers that read the column
directly. It is not scheduled in any environment.

If you do schedule it (k8s CronJob, EventBridge Schedule -> ECS RunTask,
systemd timer, plain crontab), any interval works.

Usage:
    uv run python -m app.jobs.popup_ended_transition

Exit codes:
    0 — run completed (possibly a no-op when no popup is due)
    1 — run completed but at least one popup failed; check logs
"""

import sys

from loguru import logger
from sqlmodel import Session

from app.core.db import engine
from app.services.popup_ended_transition import transition_ended_popups


def main() -> int:
    with Session(engine) as db:
        summary = transition_ended_popups(db)
    logger.info("Popup ended-transition finished: {}", summary)
    return 1 if summary.get("failures") else 0


if __name__ == "__main__":
    sys.exit(main())
