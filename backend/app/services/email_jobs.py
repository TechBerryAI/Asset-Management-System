"""Background email work: send due emails every minute, check for unanswered vendor
emails every 30 minutes. Runs only where startup is allowed to maintain the database
(production VM or a local database), never from a development PC pointed at the
company database.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.actor import acting_as
from app.services import approvals, notifications, tasqberry

logger = logging.getLogger(__name__)

SEND_EVERY_SECONDS = 60
REMIND_EVERY_SECONDS = 30 * 60


def run_once(session_factory: Callable[[], Session], *, reminders: bool) -> None:
    """One pass. Never raises: a failed pass is tried again on the next tick."""
    try:
        db = session_factory()
    except Exception:  # noqa: BLE001
        logger.exception("Email job could not open a database session")
        return
    try:
        with acting_as("system"):
            notifications.process_due(db)
            tasqberry.process_outbound(db)
            if reminders:
                tasqberry.reconcile(db)
                notifications.process_reminders(db)
                approvals.process_due_steps(db)
                notifications.process_due(db)
    except Exception:  # noqa: BLE001
        logger.exception("Email job failed")
        db.rollback()
    finally:
        db.close()


async def run_email_jobs(session_factory: Callable[[], Session]) -> None:
    last_reminders = 0.0
    while True:
        await asyncio.sleep(SEND_EVERY_SECONDS)
        due = time.monotonic() - last_reminders >= REMIND_EVERY_SECONDS
        await asyncio.to_thread(run_once, session_factory, reminders=due)
        if due:
            last_reminders = time.monotonic()
