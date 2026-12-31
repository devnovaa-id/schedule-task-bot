"""Message renderers.

All user-facing text lives here so wording and formatting can change without
touching scheduling logic or Telegram wiring.
"""

from __future__ import annotations

import html
from datetime import date, datetime

from telebot import types

from . import engine, keyboards
from .db import Database
from .models import STATUS_DONE, STATUS_EXPIRED, STATUS_SKIPPED, Progress, Task, TaskDraft

WEEKDAYS = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")

MENU_TEXT = (
    "👋 <b>Schedule Task</b>\n"
    "Pengingat kegiatan harian dengan pembagian blok waktu per jam.\n\n"
    "Pilih menu di bawah atau ketik /today."
)

HELP_TEXT = (
    "❓ <b>Bantuan</b>\n\n"
    "<b>Tambah jadwal cepat</b>\n"
    "<code>/add 07:00 Ngaji</code> harian\n"
    "<code>/add 08:00-10:00 Kuliah</code> blok dengan jam selesai\n"
    "<code>/add 2026-12-31 09:00-11:00 UTS</code> sekali jalan\n\n"
    "<b>Tombol saat pengingat muncul</b>\n"
    "✅ Selesai · ⏭️ Lewati hari ini · ⏰ Tunda 5 atau 15 menit\n"
    "Belum ditekan? Bot mengingatkan lagi setiap 5 menit.\n\n"
    "<b>Perintah</b>\n"
    "/today jadwal dan sisa waktu hari ini\n"
    "/add tambah jadwal\n"
    "/list kelola semua jadwal\n"
    "/batal batalkan input\n"
    "/help bantuan ini"
)


def esc(text: object) -> str:
    return html.escape(str(text))


def _date_title(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]} {day.year}"


def _status_icon(progress: Progress, due: datetime, at: datetime) -> str:
    if progress.status == STATUS_DONE:
        return "✅"
    if progress.status == STATUS_SKIPPED:
        return "⏭️"
    if progress.status == STATUS_EXPIRED:
        return "⌛"
    return "⏰" if due <= at else "🕒"


def confirm_text(draft: TaskDraft, conflicts: list[Task]) -> str:
    lines = ["📝 <b>Jadwal baru</b>", "", f"🕐 <b>{draft.range_label}</b> {esc(draft.title)}"]
    if draft.date:
        lines.append(f"📅 Sekali jalan: {draft.date}")
    else:
        lines.append(f"📅 {engine.days_label(draft)}")
        lines.append("Tap nama hari untuk pilih atau lepas.")
    lines.append(f"🔔 Pra-alert {draft.pre_min} menit sebelum" if draft.pre_min else "🔕 Pra-alert mati")
    for task in conflicts:
        lines.append(f"⚠️ Bentrok dengan <b>{task.range_label}</b> {esc(task.title)}")
    return "\n".join(lines)


def saved_text(task: Task) -> str:
    bell = f"🔔 Pra-alert {task.pre_min} menit" if task.pre_min else "🔕 Pra-alert mati"
    return "\n".join(
        [
            "✅ <b>Jadwal disimpan</b>",
            "",
            f"🕐 <b>{task.range_label}</b> {esc(task.title)}",
            f"📅 {engine.days_label(task)}",
            bell,
        ]
    )


def list_view(db: Database, chat_id: int) -> tuple[str, types.InlineKeyboardMarkup]:
    tasks = db.list_tasks(chat_id)
    if not tasks:
        keyboard = types.InlineKeyboardMarkup()
        keyboard.add(keyboards.button("➕ Tambah jadwal", "m:add"))
        return "📋 <b>Semua jadwal</b>\n\nBelum ada jadwal.", keyboard
    lines = ["📋 <b>Semua jadwal</b>", ""]
    for index, task in enumerate(tasks, 1):
        bell = f"🔔 {task.pre_min}m" if task.pre_min else "🔕"
        state = " · ⏸️ jeda" if not task.active else ""
        lines.append(
            f"{index}. <b>{task.range_label}</b> {esc(task.title)}\n"
            f"    {engine.days_label(task)} · {bell}{state}"
        )
    return "\n".join(lines), keyboards.task_list(tasks)


def today_view(db: Database, chat_id: int, at: datetime) -> tuple[str, types.InlineKeyboardMarkup]:
    day = at.date()
    blocks = engine.day_blocks(db.list_tasks(chat_id), day)
    if not blocks:
        keyboard = types.InlineKeyboardMarkup(row_width=2)
        keyboard.add(keyboards.button("➕ Tambah jadwal", "m:add"), keyboards.button("📋 Semua", "m:list"))
        return (
            f"📅 <b>Hari ini</b> · {_date_title(day)}\n🕐 Sekarang <b>{at:%H:%M}</b> WIB\n\n"
            "Belum ada jadwal hari ini.",
            keyboard,
        )

    progress = {task.id: db.get_progress(task.id, day) for task in blocks}
    pending = [task for task in blocks if progress[task.id].status is None]

    lines = [f"📅 <b>Hari ini</b> · {_date_title(day)}", f"🕐 Sekarang <b>{at:%H:%M}</b> WIB", ""]

    active = next(
        (
            task
            for task in pending
            if task.end_time and engine.due_dt(task, day) <= at < engine.end_dt(task, day)
        ),
        None,
    )
    if active:
        lines.append(f"▶️ <b>Sekarang</b> {active.range_label} {esc(active.title)}")
    upcoming = [task for task in pending if engine.due_dt(task, day) > at]
    if upcoming:
        following = upcoming[0]
        minutes = int((engine.due_dt(following, day) - at).total_seconds() // 60)
        lines.append(
            f"⏭️ <b>Berikutnya</b> {following.range_label} {esc(following.title)} "
            f"({engine.format_duration(minutes)} lagi)"
        )
    if active or upcoming:
        lines.append("")

    gaps = engine.free_gaps(blocks, day)
    gap_after = {start: end for start, end in gaps}
    for task in blocks:
        due = engine.due_dt(task, day)
        icon = _status_icon(progress[task.id], due, at)
        lines.append(f"{icon} <b>{task.range_label}</b> {esc(task.title)}")
        finish = engine.end_dt(task, day) or due
        if finish in gap_after:
            next_start = gap_after[finish]
            gap_min = int((next_start - finish).total_seconds() // 60)
            lines.append(
                f"🟢 <b>Kosong</b> {finish:%H:%M}-{next_start:%H:%M} · {engine.format_duration(gap_min)}"
            )

    used = sum(engine.task_duration_minutes(task) for task in blocks)
    free = sum(int((end - start).total_seconds() // 60) for start, end in gaps)
    lines.extend(["", f"⏱️ Terpakai {engine.format_duration(used)} · Kosong {engine.format_duration(free)}"])
    return "\n".join(lines), keyboards.today_keyboard(pending, day.isoformat())


def alert_text(task: Task, at: datetime, kind: str) -> str:
    title = esc(task.title)
    stamp = at.strftime("%H:%M")
    if kind == "pre":
        return f"🔔 <b>{task.pre_min} menit lagi</b>\n<b>{title}</b>\n🕐 {task.range_label} WIB"
    header = "⏰ <b>Saatnya mulai</b>" if kind == "first" else "🔁 <b>Belum selesai nih</b>"
    return f"{header}\n<b>{title}</b>\n🕐 {task.range_label} WIB"


def result_card(title: str, line: str) -> str:
    return f"{line}\n<b>{esc(title)}</b>"


def snooze_card(title: str, minutes: int, until: datetime) -> str:
    return f"⏰ <b>{esc(title)}</b> ditunda {minutes} menit. Diingatkan lagi pukul {until:%H:%M}."


def is_today_view(message) -> bool:
    """True when an inline message is the /today timeline."""
    return bool(message.text and message.text.startswith("📅"))


def is_list_view(message) -> bool:
    """True when an inline message is the /list manager."""
    return bool(message.text and message.text.startswith("📋"))
