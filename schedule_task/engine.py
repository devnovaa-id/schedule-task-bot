"""Pure scheduling rules.

This module has no I/O and no Telegram dependency, so every rule in it can be
unit tested with plain dataclasses and fixed clocks.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Iterable, Literal
from zoneinfo import ZoneInfo

from .models import ALL_DAYS, DAY_NAMES, Task, TaskDraft, Progress

TZ = ZoneInfo("Asia/Jakarta")
DEFAULT_PRE_MINUTES = 10
REPEAT_MINUTES = 5
# Pra-alert only fires in this short window right after its exact time.
# Anything later means the moment was missed and must not be announced late.
PRE_ALERT_WINDOW = timedelta(seconds=60)

_ADD_PATTERN = re.compile(
    r"^(?:(\d{4}-\d{2}-\d{2})\s+)?"  # optional one-off date
    r"(\d{1,2})[:.](\d{2})"  # start time
    r"(?:\s*[-–]\s*(\d{1,2})[:.](\d{2}))?"  # optional end time
    r"\s+(.+)$",  # title
)


def now() -> datetime:
    """Current time in the bot timezone."""
    return datetime.now(TZ)


def parse_clock(text: str) -> str:
    """Normalize ``H:MM`` / ``HH.MM`` into zero-padded ``HH:MM``."""
    hour, minute = text.strip().split(":")
    hour, minute = int(hour), int(minute)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"invalid clock value: {text!r}")
    return f"{hour:02d}:{minute:02d}"


def parse_task_input(text: str, today: date | None = None) -> TaskDraft | None:
    """Parse quick-add input.

    Accepted forms::

        07:00 Ngaji
        08:00-10:00 Kuliah
        2026-12-31 09:00-11:00 UTS Rekayasa

    Recurring drafts default to the weekday of ``today`` (or the current
    timezone date), not to every day.

    Returns ``None`` when the text does not match any accepted form.
    """
    match = _ADD_PATTERN.match(text.strip())
    if not match:
        return None
    raw_date, start_h, start_m, end_h, end_m, title = match.groups()
    try:
        start = parse_clock(f"{start_h}:{start_m}")
        end = parse_clock(f"{end_h}:{end_m}") if end_h else None
    except ValueError:
        return None
    if end and to_minutes(end) <= to_minutes(start):
        return None
    day = None
    if raw_date:
        try:
            day = date.fromisoformat(raw_date).isoformat()
        except ValueError:
            return None
    title = title.strip()[:80]
    if not title:
        return None
    reference = today or now().date()
    return TaskDraft(
        title=title,
        time=start,
        end_time=end,
        date=day,
        days=1 << reference.weekday(),
        pre_min=DEFAULT_PRE_MINUTES,
    )


def to_minutes(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def task_duration_minutes(task: Task | TaskDraft) -> int:
    """Length of a block. A task without an end time counts as a point in time."""
    if not task.end_time:
        return 0
    return max(0, to_minutes(task.end_time) - to_minutes(task.time))


def format_duration(minutes: int) -> str:
    """Compact Indonesian duration, e.g. ``1j 30m`` or ``45m``."""
    minutes = max(0, int(minutes))
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return f"{hours}j {rest}m"
    if hours:
        return f"{hours}j"
    return f"{rest}m"


def matches_day(task: Task | TaskDraft, day: date) -> bool:
    """True when the task occurs on the given calendar date."""
    if task.date:
        return task.date == day.isoformat()
    return bool((task.days >> day.weekday()) & 1)


def days_label(task: Task | TaskDraft) -> str:
    """Short Indonesian description of the repeat rule."""
    if task.date:
        return task.date
    if task.days == ALL_DAYS:
        return "tiap hari"
    return ",".join(DAY_NAMES[i] for i in range(7) if (task.days >> i) & 1)


def due_dt(task: Task | TaskDraft, day: date) -> datetime:
    hour, minute = map(int, task.time.split(":"))
    return datetime.combine(day, time(hour, minute), TZ)


def end_dt(task: Task | TaskDraft, day: date) -> datetime | None:
    if not task.end_time:
        return None
    hour, minute = map(int, task.end_time.split(":"))
    return datetime.combine(day, time(hour, minute), TZ)


def next_alert_time(task: Task, progress: Progress, day: date) -> datetime:
    """Earliest moment the next reminder for this task should be delivered."""
    candidate = due_dt(task, day)
    if progress.last_alert:
        candidate = max(candidate, progress.last_alert + timedelta(minutes=REPEAT_MINUTES))
    if progress.snooze_until:
        candidate = max(candidate, progress.snooze_until)
    return candidate


def plan_alert(task: Task, progress: Progress, at: datetime) -> Literal["pre", "alert"] | None:
    """Decide whether the ticker should send something for this task right now."""
    if not task.active or not matches_day(task, at.date()):
        return None
    if progress.status:
        return None
    due = due_dt(task, at.date())
    pre = task.pre_min or 0
    if pre and not progress.pre_sent:
        pre_time = due - timedelta(minutes=pre)
        if pre_time <= at < min(due, pre_time + PRE_ALERT_WINDOW):
            return "pre"
    if at >= next_alert_time(task, progress, at.date()):
        return "alert"
    return None


def minutes_until(task: Task | TaskDraft, at: datetime) -> int:
    """Whole minutes until the task starts, rounded to the nearest minute."""
    remaining = (due_dt(task, at.date()) - at).total_seconds()
    return max(1, round(remaining / 60))


def day_blocks(tasks: Iterable[Task], day: date) -> list[Task]:
    """Active tasks that fall on ``day``, ordered by start time."""
    blocks = [task for task in tasks if task.active and matches_day(task, day)]
    return sorted(blocks, key=lambda task: (task.time, task.end_time or task.time))


def free_gaps(blocks: list[Task], day: date) -> list[tuple[datetime, datetime]]:
    """Empty intervals between consecutive blocks of the day."""
    gaps: list[tuple[datetime, datetime]] = []
    for current, following in pairwise(blocks):
        current_end = end_dt(current, day) or due_dt(current, day)
        following_start = due_dt(following, day)
        if following_start > current_end:
            gaps.append((current_end, following_start))
    return gaps


def _same_day(left: Task | TaskDraft, right: Task | TaskDraft) -> bool:
    if left.date and right.date:
        return left.date == right.date
    if left.date:
        return matches_day(right, date.fromisoformat(left.date))
    if right.date:
        return matches_day(left, date.fromisoformat(right.date))
    return bool(left.days & right.days)


def _time_overlap(left: Task | TaskDraft, right: Task | TaskDraft) -> bool:
    left_start = to_minutes(left.time)
    left_end = to_minutes(left.end_time) if left.end_time else left_start
    right_start = to_minutes(right.time)
    right_end = to_minutes(right.end_time) if right.end_time else right_start
    if left_start == right_start:
        return True
    return left_start < right_end and right_start < left_end


def find_overlaps(candidate: Task | TaskDraft, others: Iterable[Task]) -> list[Task]:
    """Existing tasks whose day and time block collide with ``candidate``."""
    return [
        task
        for task in others
        if task.active
        and getattr(task, "id", None) != getattr(candidate, "id", None)
        and _same_day(candidate, task)
        and _time_overlap(candidate, task)
    ]
