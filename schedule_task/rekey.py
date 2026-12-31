"""Rotate the database encryption key in place.

Usage::

    DB_KEY=old-key NEW_DB_KEY=new-key python -m schedule_task.rekey

Both keys must be at least 32 characters. After the command succeeds, replace
``DB_KEY`` in ``.env`` with ``NEW_DB_KEY`` and restart the bot.
"""

from __future__ import annotations

import os
import sys

from .config import BASE_DIR, DEFAULT_DB_NAME, load_env
from .db import Database
from .security import validate_key


def main() -> int:
    load_env()
    try:
        old_key = validate_key(os.environ.get("DB_KEY", ""))
        new_key = validate_key(os.environ.get("NEW_DB_KEY", ""))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if old_key == new_key:
        print("error: NEW_DB_KEY harus berbeda dari DB_KEY", file=sys.stderr)
        return 1
    path = os.environ.get("DB_PATH", str(BASE_DIR / DEFAULT_DB_NAME))
    database = Database(path, old_key)
    database.rekey(new_key)
    try:
        Database(path, new_key).active_tasks()
    except Exception as error:
        print(f"error: verifikasi kunci baru gagal: {error}", file=sys.stderr)
        return 1
    print("OK: database sudah dienkripsi ulang. Ganti DB_KEY di .env dengan NEW_DB_KEY lalu restart bot.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
