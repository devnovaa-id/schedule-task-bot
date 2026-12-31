"""Key generation and validation helpers for database encryption."""

from __future__ import annotations

import secrets

MIN_KEY_LENGTH = 32


def generate_key() -> str:
    """Return a fresh URL-safe 256-bit key for SQLCipher."""
    return secrets.token_urlsafe(32)


def validate_key(key: str) -> str:
    """Reject empty or short database keys before they reach SQLCipher."""
    key = (key or "").strip()
    if len(key) < MIN_KEY_LENGTH:
        raise ValueError(f"DB_KEY minimal {MIN_KEY_LENGTH} karakter. Buat dengan: python -m schedule_task.security")
    return key


if __name__ == "__main__":
    print(generate_key())
