"""Application entry point. Run with ``python -m schedule_task``."""

from __future__ import annotations

import logging

import telebot
from telebot import types

from .config import load_settings
from .db import Database
from .handlers import Handlers
from .scheduler import Scheduler

logger = logging.getLogger(__name__)

COMMANDS = (
    types.BotCommand("start", "Buka menu utama"),
    types.BotCommand("today", "Jadwal dan sisa waktu hari ini"),
    types.BotCommand("add", "Tambah jadwal"),
    types.BotCommand("list", "Kelola semua jadwal"),
    types.BotCommand("batal", "Batalkan input"),
    types.BotCommand("help", "Bantuan"),
)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    db = Database(settings.db_path, settings.db_key)
    db.init_schema()

    bot = telebot.TeleBot(settings.token, parse_mode="HTML")
    Handlers(bot, db).register()
    try:
        bot.set_my_commands(COMMANDS)
    except Exception:
        logger.warning("could not register bot commands with Telegram", exc_info=True)

    Scheduler(bot, db).start()
    logo = bot.get_me()
    logger.info("bot @%s started", logo.username)
    bot.infinity_polling(timeout=20, long_polling_timeout=10, logger_level=logging.WARNING)


if __name__ == "__main__":
    main()
