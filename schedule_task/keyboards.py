"""Inline keyboard builders.

Keeping every callback_data format in one module makes handlers and keyboards
easy to evolve together.
"""

from __future__ import annotations


from telebot import types

from .models import DAY_NAMES, Task, TaskDraft


def button(text: str, data: str) -> types.InlineKeyboardButton:
    return types.InlineKeyboardButton(text, callback_data=data)


def _menu_row(keyboard: types.InlineKeyboardMarkup) -> None:
    keyboard.add(button("📅 Hari ini", "m:today"), button("➕ Tambah jadwal", "m:add"))


def main_menu() -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=2)
    _menu_row(keyboard)
    keyboard.add(button("📋 Semua jadwal", "m:list"), button("❓ Bantuan", "m:help"))
    return keyboard


def confirm_keyboard(draft: TaskDraft) -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=4)
    if not draft.date:
        row: list[types.InlineKeyboardButton] = []
        for index, name in enumerate(DAY_NAMES):
            mark = "✅" if (draft.days >> index) & 1 else "▫️"
            row.append(button(mark + name, f"wd:{index}"))
            if len(row) == 4:
                keyboard.add(*row)
                row = []
        if row:
            keyboard.add(*row)
    bell = f"🔔 Pra-alert {draft.pre_min}m" if draft.pre_min else "🔕 Pra-alert mati"
    keyboard.add(button(bell, "wp"))
    keyboard.add(button("💾 Simpan", "ws"), button("❌ Batal", "wc"))
    return keyboard


def alert_keyboard(task: Task, day_iso: str) -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        button("✅ Selesai", f"ack:{task.id}:{day_iso}"),
        button("⏭️ Lewati", f"skip:{task.id}:{day_iso}"),
    )
    keyboard.add(
        button("⏰ 5 menit", f"snz:{task.id}:{day_iso}:5"),
        button("⏰ 15 menit", f"snz:{task.id}:{day_iso}:15"),
    )
    return keyboard


def today_keyboard(pending: list[Task], day_iso: str) -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=2)
    for task in pending:
        keyboard.add(
            button(f"✅ {task.range_label} {task.title[:16]}", f"ack:{task.id}:{day_iso}"),
            button("⏭️", f"skip:{task.id}:{day_iso}"),
        )
    _menu_row(keyboard)
    keyboard.add(button("📋 Semua", "m:list"), button("❓ Bantuan", "m:help"))
    return keyboard


def task_list(tasks: list[Task]) -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=2)
    for task in tasks:
        action = "▶️ " if not task.active else "⏸️ "
        label = action + f"{task.range_label} {task.title[:14]}"
        keyboard.add(button(label, f"tog:{task.id}"), button("🗑️", f"del:{task.id}"))
    _menu_row(keyboard)
    return keyboard


def saved_keyboard() -> types.InlineKeyboardMarkup:
    keyboard = types.InlineKeyboardMarkup(row_width=2)
    keyboard.add(button("📅 Hari ini", "m:today"), button("➕ Tambah lagi", "m:add"))
    return keyboard
