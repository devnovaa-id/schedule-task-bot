"""SQLite persistence layer.

Every operation opens a short-lived connection, which keeps the class safe to
call from the polling worker threads and the scheduler thread at the same time.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from .models import Progress, Task

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    time TEXT NOT NULL,
    end_time TEXT,
    days INTEGER NOT NULL DEFAULT 127,
    date TEXT,
    pre_min INTEGER NOT NULL DEFAULT 10,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_chat ON tasks(chat_id);
CREATE INDEX IF NOT EXISTS idx_tasks_active ON tasks(active);

CREATE TABLE IF NOT EXISTS progress (
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    pre_sent INTEGER NOT NULL DEFAULT 0,
    status TEXT,
    snooze_until TEXT,
    last_alert TEXT,
    PRIMARY KEY (task_id, date)
);
"""

_PROGRESS_COLUMNS = {"pre_sent", "status", "snooze_until", "last_alert"}


class Database:
    """Thin data-access object around SQLite."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA)

    @staticmethod
    def _to_task(row: sqlite3.Row) -> Task:
        return Task(
            id=row["id"],
            chat_id=row["chat_id"],
            title=row["title"],
            time=row["time"],
            end_time=row["end_time"],
            days=row["days"],
            date=row["date"],
            pre_min=row["pre_min"],
            active=bool(row["active"]),
            created_at=row["created_at"],
        )

    def add_task(
        self,
        chat_id: int,
        title: str,
        time: str,
        end_time: str | None,
        days: int,
        date: str | None,
        pre_min: int,
    ) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO tasks(chat_id, title, time, end_time, days, date, pre_min, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (chat_id, title, time, end_time, days, date, pre_min, datetime.now().isoformat(timespec="seconds")),
            )
            return int(cursor.lastrowid)

    def get_task(self, task_id: int) -> Task | None:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._to_task(row) if row else None

    def list_tasks(self, chat_id: int) -> list[Task]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT * FROM tasks WHERE chat_id = ? ORDER BY time, title", (chat_id,)
            ).fetchall()
        return [self._to_task(row) for row in rows]

    def active_tasks(self) -> list[Task]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute("SELECT * FROM tasks WHERE active = 1 ORDER BY time").fetchall()
        return [self._to_task(row) for row in rows]

    def delete_task(self, task_id: int, chat_id: int) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM tasks WHERE id = ? AND chat_id = ?", (task_id, chat_id))
            return cursor.rowcount > 0

    def toggle_task(self, task_id: int, chat_id: int) -> bool | None:
        """Flip the active flag. Returns the new state, or ``None`` when not found."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT active FROM tasks WHERE id = ? AND chat_id = ?", (task_id, chat_id)
            ).fetchone()
            if not row:
                return None
            new_state = 0 if row["active"] else 1
            connection.execute("UPDATE tasks SET active = ? WHERE id = ?", (new_state, task_id))
            return bool(new_state)

    def get_progress(self, task_id: int, day: date) -> Progress:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM progress WHERE task_id = ? AND date = ?", (task_id, day.isoformat())
            ).fetchone()
        if not row:
            return Progress()
        return Progress(
            pre_sent=bool(row["pre_sent"]),
            status=row["status"],
            snooze_until=_parse_dt(row["snooze_until"]),
            last_alert=_parse_dt(row["last_alert"]),
        )

    def update_progress(self, task_id: int, day: date, **fields) -> None:
        """Upsert selected progress columns for one task on one date."""
        unknown = set(fields) - _PROGRESS_COLUMNS
        if unknown:
            raise ValueError(f"unknown progress columns: {', '.join(sorted(unknown))}")
        if not fields:
            return
        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [_format_value(value) for value in fields.values()]
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO progress(task_id, date) VALUES (?, ?)", (task_id, day.isoformat())
            )
            connection.execute(
                f"UPDATE progress SET {assignments} WHERE task_id = ? AND date = ?",
                (*values, task_id, day.isoformat()),
            )


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _format_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return int(value)
    return value
