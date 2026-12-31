"""Telegram update handlers."""

from __future__ import annotations

import logging
from datetime import date, timedelta

from telebot import types

from . import engine, keyboards, views
from .db import Database
from .models import STATUS_DONE, STATUS_EXPIRED, STATUS_SKIPPED, TaskDraft

logger = logging.getLogger(__name__)

ADD_FORMAT_HINT = (
    "Format belum cocok. Contoh:\n"
    "<code>07:00 Ngaji</code>\n"
    "<code>08:00-10:00 Kuliah</code>\n"
    "<code>2026-12-31 09:00 UTS</code>"
)


class Handlers:
    """Wires Telegram commands and callbacks to the database and engine."""

    def __init__(self, bot, db: Database) -> None:
        self.bot = bot
        self.db = db
        # Per-chat transient state. If the process restarts mid-wizard the user
        # simply starts `/add` again; nothing important is lost.
        self.pending: dict[int, TaskDraft] = {}
        self.awaiting: set[int] = set()

    def register(self) -> None:
        self.bot.message_handler(commands=["start", "menu"])(self.cmd_start)
        self.bot.message_handler(commands=["help"])(self.cmd_help)
        self.bot.message_handler(commands=["today"])(self.cmd_today)
        self.bot.message_handler(commands=["list"])(self.cmd_list)
        self.bot.message_handler(commands=["batal"])(self.cmd_cancel)
        self.bot.message_handler(commands=["add"])(self.cmd_add)
        self.bot.message_handler(func=lambda message: True, content_types=["text"])(self.on_text)
        self.bot.callback_query_handler(func=lambda call: True)(self.on_callback)

    def _send_confirm(self, chat_id: int) -> None:
        draft = self.pending[chat_id]
        conflicts = engine.find_overlaps(draft, self.db.list_tasks(chat_id))
        self.bot.send_message(
            chat_id, views.confirm_text(draft, conflicts), reply_markup=keyboards.confirm_keyboard(draft)
        )

    def _edit_confirm(self, chat_id: int, message_id: int) -> None:
        draft = self.pending[chat_id]
        conflicts = engine.find_overlaps(draft, self.db.list_tasks(chat_id))
        self.bot.edit_message_text(
            views.confirm_text(draft, conflicts),
            chat_id,
            message_id,
            reply_markup=keyboards.confirm_keyboard(draft),
        )

    def cmd_start(self, message) -> None:
        self.bot.send_message(message.chat.id, views.MENU_TEXT, reply_markup=keyboards.main_menu())

    def cmd_help(self, message) -> None:
        self.bot.send_message(message.chat.id, views.HELP_TEXT, reply_markup=keyboards.main_menu())

    def cmd_today(self, message) -> None:
        text, keyboard = views.today_view(self.db, message.chat.id, engine.now())
        self.bot.send_message(message.chat.id, text, reply_markup=keyboard)

    def cmd_list(self, message) -> None:
        text, keyboard = views.list_view(self.db, message.chat.id)
        self.bot.send_message(message.chat.id, text, reply_markup=keyboard)

    def cmd_cancel(self, message) -> None:
        chat_id = message.chat.id
        self.awaiting.discard(chat_id)
        self.pending.pop(chat_id, None)
        self.bot.send_message(chat_id, "Dibatalkan. Ketik /menu untuk kembali.")

    def cmd_add(self, message) -> None:
        chat_id = message.chat.id
        parts = message.text.split(maxsplit=1)
        if len(parts) == 2:
            draft = engine.parse_task_input(parts[1])
            if not draft:
                self.bot.reply_to(message, ADD_FORMAT_HINT)
                return
            self.pending[chat_id] = draft
            self._send_confirm(chat_id)
            return
        self._ask_for_task(chat_id)

    def _ask_for_task(self, chat_id: int) -> None:
        self.awaiting.add(chat_id)
        self.bot.send_message(
            chat_id,
            "Kirim <b>jam dan nama kegiatan</b>. Contoh:\n"
            "<code>07:00 Ngaji</code>\n"
            "<code>08:00-10:00 Kuliah</code>\n"
            "<code>2026-12-31 09:00 UTS</code>\n\n"
            "Ketik /batal untuk membatalkan.",
        )

    def on_text(self, message) -> None:
        chat_id = message.chat.id
        if chat_id not in self.awaiting:
            self.bot.send_message(chat_id, "Ketik /menu untuk membuka menu.")
            return
        draft = engine.parse_task_input(message.text)
        if not draft:
            self.bot.reply_to(message, ADD_FORMAT_HINT)
            return
        self.awaiting.discard(chat_id)
        self.pending[chat_id] = draft
        self._send_confirm(chat_id)

    def on_callback(self, call) -> None:
        chat_id = call.message.chat.id
        message_id = call.message.message_id
        data = call.data or ""
        if data.startswith("m:"):
            self._handle_menu(call, data[2:])
        elif data == "wp":
            self._toggle_pre_alert(call)
        elif data.startswith("wd:"):
            self._toggle_weekday(call, int(data[3:]))
        elif data == "ws":
            self._save_draft(call)
        elif data == "wc":
            self._cancel_draft(call)
        elif data.startswith(("ack:", "skip:", "snz:")):
            self._handle_reminder_action(call)
        elif data.startswith(("tog:", "del:")):
            self._handle_list_action(call)
        logger.debug("unhandled callback data %r from chat %s", data, chat_id)

    def _handle_menu(self, call, action: str) -> None:
        chat_id = call.message.chat.id
        message_id = call.message.message_id
        if action == "today":
            self.bot.answer_callback_query(call.id)
            text, keyboard = views.today_view(self.db, chat_id, engine.now())
            self.bot.edit_message_text(text, chat_id, message_id, reply_markup=keyboard)
        elif action == "add":
            self.bot.answer_callback_query(call.id)
            self._ask_for_task(chat_id)
        elif action == "list":
            self.bot.answer_callback_query(call.id)
            text, keyboard = views.list_view(self.db, chat_id)
            self.bot.edit_message_text(text, chat_id, message_id, reply_markup=keyboard)
        elif action == "help":
            self.bot.answer_callback_query(call.id)
            self.bot.edit_message_text(views.HELP_TEXT, chat_id, message_id, reply_markup=keyboards.main_menu())

    def _require_draft(self, call) -> TaskDraft | None:
        draft = self.pending.get(call.message.chat.id)
        if not draft:
            self.bot.answer_callback_query(call.id, "Sesi habis, mulai lagi lewat /add.")
        return draft

    def _toggle_weekday(self, call, index: int) -> None:
        draft = self._require_draft(call)
        if not draft:
            return
        draft.days ^= 1 << index
        self.bot.answer_callback_query(call.id)
        self._edit_confirm(call.message.chat.id, call.message.message_id)

    def _toggle_pre_alert(self, call) -> None:
        draft = self._require_draft(call)
        if not draft:
            return
        draft.pre_min = 0 if draft.pre_min else engine.DEFAULT_PRE_MINUTES
        self.bot.answer_callback_query(call.id)
        self._edit_confirm(call.message.chat.id, call.message.message_id)

    def _save_draft(self, call) -> None:
        draft = self._require_draft(call)
        if not draft:
            return
        chat_id = call.message.chat.id
        if not draft.date and draft.days == 0:
            self.bot.answer_callback_query(call.id, "Pilih minimal satu hari.", show_alert=True)
            return
        task_id = self.db.add_task(
            chat_id, draft.title, draft.time, draft.end_time, draft.days, draft.date, draft.pre_min
        )
        task = self.db.get_task(task_id)
        today = engine.now().date()
        if engine.matches_day(task, today) and engine.due_dt(task, today) <= engine.now():
            # A schedule added after its time has passed should not fire today.
            self.db.update_progress(task_id, today, status=STATUS_EXPIRED)
        self.pending.pop(chat_id, None)
        self.bot.answer_callback_query(call.id, "Tersimpan.")
        self.bot.edit_message_text(
            views.saved_text(task), chat_id, call.message.message_id, reply_markup=keyboards.saved_keyboard()
        )

    def _cancel_draft(self, call) -> None:
        self.pending.pop(call.message.chat.id, None)
        self.bot.answer_callback_query(call.id)
        self.bot.edit_message_text(
            "❌ Dibatalkan. Ketik /menu untuk kembali.", call.message.chat.id, call.message.message_id
        )

    def _handle_reminder_action(self, call) -> None:
        parts = (call.data or "").split(":")
        action, task_id, day = parts[0], int(parts[1]), date.fromisoformat(parts[2])
        chat_id = call.message.chat.id
        message_id = call.message.message_id
        task = self.db.get_task(task_id)
        if not task or task.chat_id != chat_id:
            self.bot.answer_callback_query(call.id, "Jadwal tidak ditemukan.")
            return
        if action == "ack":
            self.db.update_progress(task_id, day, status=STATUS_DONE)
            self.bot.answer_callback_query(call.id, "Selesai ✅")
            card = views.result_card(task.title, "✅ <i>Selesai</i>")
        elif action == "skip":
            self.db.update_progress(task_id, day, status=STATUS_SKIPPED)
            self.bot.answer_callback_query(call.id, "Dilewati ⏭️")
            card = views.result_card(task.title, "⏭️ <i>Dilewati hari ini</i>")
        else:
            minutes = int(parts[3])
            until = engine.now() + timedelta(minutes=minutes)
            self.db.update_progress(task_id, day, snooze_until=until)
            self.bot.answer_callback_query(call.id, f"Ditunda {minutes} menit ⏰")
            card = views.snooze_card(task.title, minutes, until)
        if views.is_today_view(call.message):
            text, keyboard = views.today_view(self.db, chat_id, engine.now())
            self.bot.edit_message_text(text, chat_id, message_id, reply_markup=keyboard)
        else:
            self.bot.edit_message_text(card, chat_id, message_id)

    def _handle_list_action(self, call) -> None:
        chat_id = call.message.chat.id
        task_id = int((call.data or "").split(":")[1])
        if call.data.startswith("tog:"):
            active = self.db.toggle_task(task_id, chat_id)
            self.bot.answer_callback_query(call.id, "Diaktifkan ▶️" if active else "Dijeda ⏸️")
        else:
            self.db.delete_task(task_id, chat_id)
            self.bot.answer_callback_query(call.id, "Dihapus 🗑️")
        if views.is_list_view(call.message):
            text, keyboard = views.list_view(self.db, chat_id)
            self.bot.edit_message_text(text, chat_id, call.message.message_id, reply_markup=keyboard)
