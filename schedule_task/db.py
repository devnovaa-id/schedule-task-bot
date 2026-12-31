"""Encrypted SQLite persistence layer backed by SQLCipher.

The database file is encrypted at rest with the key from ``DB_KEY``. Every
operation opens a short-lived connection, which keeps the class safe to call
from the polling worker threads and the scheduler thread at the same time.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3 as plain_sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Iterator

import sqlcipher3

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
_PLAIN_HEADER = b"SQLite format 3\x00"
_KDF_SALT = b"schedule-task:sqlcipher:v1"
_KDF_ITERATIONS = 200_000


@lru_cache(maxsize=8)
def _derive_raw_key(passphrase: str) -> str:
    """Derive a 256-bit SQLCipher raw key once per passphrase.

    SQLCipher's built-in KDF runs on every new connection, which is slow for a
    short-lived-connection design. Deriving once with PBKDF2-HMAC-SHA512 and
    passing a raw key keeps the same key strength with fast reconnects.
    """
    return hashlib.pbkdf2_hmac("sha512", passphrase.encode("utf-8"), _KDF_SALT, _KDF_ITERATIONS, dklen=32).hex()


def _key_pragma(passphrase: str) -> str:
    return f"PRAGMA key = \"x'{_derive_raw_key(passphrase)}'\""


class Database:
    """Data-access object over an encrypted SQLCipher database."""

    def __init__(self, path: str | Path, key: str) -> None:
        if not key:
            raise ValueError("database key is required")
        self.path = Path(path)
        self._key = key

    def _connect(self) -> sqlcipher3.Connection:
        connection = sqlcipher3.connect(str(self.path))
        connection.row_factory = sqlcipher3.Row
        # PRAGMA key must run before any statement that reads the database.
        connection.execute(_key_pragma(self._key))
        connection.execute("PRAGMA cipher_memory_security = ON")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlcipher3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init_schema(self) -> None:
        self._migrate_plaintext_if_needed()
        with self._transaction() as connection:
            try:
                connection.executescript(SCHEMA)
            except Exception as error:
                raise RuntimeError(
                    "Database tidak bisa dibuka. Pastikan DB_KEY benar dan tidak berubah."
                ) from error
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def _migrate_plaintext_if_needed(self) -> None:
        """Encrypt a legacy plaintext SQLite file in place, once."""
        if not self.path.exists() or self.path.stat().st_size == 0:
            return
        with self.path.open("rb") as handle:
            header = handle.read(len(_PLAIN_HEADER))
        if header != _PLAIN_HEADER:
            return

        with closing(plain_sqlite3.connect(str(self.path))) as plain:
            plain.row_factory = plain_sqlite3.Row
            tasks = plain.execute("SELECT * FROM tasks").fetchall()
            progress = plain.execute("SELECT * FROM progress").fetchall()

        temp_path = self.path.with_name(self.path.name + ".enc")
        if temp_path.exists():
            temp_path.unlink()
        encrypted = sqlcipher3.connect(str(temp_path))
        try:
            encrypted.execute(_key_pragma(self._key))
            encrypted.execute("PRAGMA cipher_memory_security = ON")
            encrypted.execute("PRAGMA foreign_keys = ON")
            encrypted.executescript(SCHEMA)
            encrypted.executemany(
                """INSERT INTO tasks(id, chat_id, title, time, end_time, days, date, pre_min, active, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [tuple(row) for row in tasks],
            )
            encrypted.executemany(
                "INSERT INTO progress(task_id, date, pre_sent, status, snooze_until, last_alert) VALUES (?, ?, ?, ?, ?, ?)",
                [tuple(row) for row in progress],
            )
            encrypted.commit()
            encrypted.close()
        except Exception:
            encrypted.close()
            temp_path.unlink(missing_ok=True)
            raise
        os.replace(temp_path, self.path)

    @staticmethod
    def _to_task(row: sqlcipher3.Row) -> Task:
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
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                INSERT INTO tasks(chat_id, title, time, end_time, days, date, pre_min, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (chat_id, title, time, end_time, days, date, pre_min, datetime.now().isoformat(timespec="seconds")),
            )
            return int(cursor.lastrowid)

    def get_task(self, task_id: int) -> Task | None:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._to_task(row) if row else None

    def list_tasks(self, chat_id: int) -> list[Task]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM tasks WHERE chat_id = ? ORDER BY time, title", (chat_id,)
            ).fetchall()
        return [self._to_task(row) for row in rows]

    def active_tasks(self) -> list[Task]:
        with closing(self._connect()) as connection:
            rows = connection.execute("SELECT * FROM tasks WHERE active = 1 ORDER BY time").fetchall()
        return [self._to_task(row) for row in rows]

    def delete_task(self, task_id: int, chat_id: int) -> bool:
        with self._transaction() as connection:
            cursor = connection.execute("DELETE FROM tasks WHERE id = ? AND chat_id = ?", (task_id, chat_id))
            return cursor.rowcount > 0

    def toggle_task(self, task_id: int, chat_id: int) -> bool | None:
        """Flip the active flag. Returns the new state, or ``None`` when not found."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT active FROM tasks WHERE id = ? AND chat_id = ?", (task_id, chat_id)
            ).fetchone()
            if not row:
                return None
            new_state = 0 if row["active"] else 1
            connection.execute("UPDATE tasks SET active = ? WHERE id = ?", (new_state, task_id))
            return bool(new_state)

    def rekey(self, new_key: str) -> None:
        """Re-encrypt the whole database with a new passphrase."""
        if not new_key:
            raise ValueError("new database key is required")
        pragma = f"PRAGMA rekey = \"x'{_derive_raw_key(new_key)}'\""
        with self._transaction() as connection:
            connection.execute(pragma)
        self._key = new_key

    def get_progress(self, task_id: int, day: date) -> Progress:
        with closing(self._connect()) as connection:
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
        with self._transaction() as connection:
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
