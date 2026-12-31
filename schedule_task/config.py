"""Environment loading and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .security import validate_key

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_NAME = "schedules.db"


@dataclass(frozen=True)
class Settings:
    token: str
    db_path: Path
    db_key: str


def load_env(path: Path = BASE_DIR / ".env") -> None:
    """Load ``KEY=VALUE`` lines into the environment without overriding real env vars."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def load_settings(env_file: Path = BASE_DIR / ".env") -> Settings:
    load_env(env_file)
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN belum diisi. Salin .env.example ke .env lalu isi token dari @BotFather.")
    raw_key = os.environ.get("DB_KEY", "")
    try:
        db_key = validate_key(raw_key)
    except ValueError as error:
        raise SystemExit(
            "DB_KEY belum diisi atau terlalu pendek. Buat dengan: "
            "python -m schedule_task.security lalu simpan di .env"
        ) from error
    db_path = Path(os.environ.get("DB_PATH", BASE_DIR / DEFAULT_DB_NAME))
    return Settings(token=token, db_path=db_path, db_key=db_key)
