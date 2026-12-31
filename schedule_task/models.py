"""Domain models shared by storage, scheduling, and presentation layers."""

from dataclasses import dataclass
from datetime import datetime

ALL_DAYS = 0b1111111
DAY_NAMES = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")

STATUS_DONE = "done"
STATUS_SKIPPED = "skipped"
STATUS_EXPIRED = "expired"


@dataclass(frozen=True)
class Task:
    """One reminder block owned by a Telegram chat."""

    id: int
    chat_id: int
    title: str
    time: str
    end_time: str | None
    days: int
    date: str | None
    pre_min: int
    active: bool
    created_at: str

    @property
    def range_label(self) -> str:
        """Human readable time block, e.g. ``08:00-10:00`` or ``08:00``."""
        if self.end_time:
            return f"{self.time}-{self.end_time}"
        return self.time


@dataclass(frozen=True)
class Progress:
    """State of one task on one calendar date."""

    pre_sent: bool = False
    status: str | None = None
    snooze_until: datetime | None = None
    last_alert: datetime | None = None


@dataclass
class TaskDraft:
    """Mutable task data while the user is still in the add-schedule wizard."""

    title: str
    time: str
    end_time: str | None
    date: str | None
    days: int = ALL_DAYS
    pre_min: int = 10

    @property
    def range_label(self) -> str:
        if self.end_time:
            return f"{self.time}-{self.end_time}"
        return self.time
