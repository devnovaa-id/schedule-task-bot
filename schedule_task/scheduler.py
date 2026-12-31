"""Background reminder loop.

The loop polls the database instead of holding timers in memory. A restart,
redeploy, or edited schedule therefore never loses or duplicates a reminder;
progress rows in SQLite record what was already sent today.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from . import cards, engine, keyboards, views
from .db import Database

logger = logging.getLogger(__name__)

TICK_SECONDS = 15


class Scheduler:
    """Checks due tasks every tick and sends Telegram reminders."""

    def __init__(self, bot, db: Database, tick_seconds: float = TICK_SECONDS) -> None:
        self.bot = bot
        self.db = db
        self.tick_seconds = tick_seconds
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="reminder-ticker", daemon=True)
        self._thread.start()
        logger.info("scheduler started, tick every %ss", self.tick_seconds)

    def _loop(self) -> None:
        while True:
            try:
                self.check_once(engine.now())
            except Exception:
                logger.exception("reminder tick failed")
            time.sleep(self.tick_seconds)

    def check_once(self, at: datetime) -> int:
        """Send every reminder due at ``at``. Returns number of messages sent."""
        sent = 0
        day = at.date()
        for task in self.db.active_tasks():
            progress = self.db.get_progress(task.id, day)
            action = engine.plan_alert(task, progress, at)
            if not action:
                continue
            kind = "pre" if action == "pre" else ("first" if progress.last_alert is None else "repeat")
            markup = keyboards.alert_keyboard(task, day.isoformat()) if action == "alert" else None
            try:
                self.bot.send_photo(
                    task.chat_id,
                    views.photo_input(cards.render_alert(task, at, kind)),
                    caption=views.alert_caption(task, at, kind),
                    reply_markup=markup,
                    parse_mode="HTML",
                )
            except Exception:
                # Leave progress untouched so the next tick retries the alert.
                logger.exception("failed to send reminder for task %s", task.id)
                continue
            if action == "pre":
                self.db.update_progress(task.id, day, pre_sent=True)
            else:
                self.db.update_progress(task.id, day, last_alert=at)
            sent += 1
        return sent
