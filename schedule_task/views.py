"""Message renderers.

All user-facing text lives here so wording and formatting can change without
touching scheduling logic or Telegram wiring. Rich cards are rendered by
``cards.py``; this module produces the captions that accompany them.
"""

from __future__ import annotations

import html
import io
from datetime import date, datetime

from telebot import types

from . import cards, engine, keyboards
from .db import Database
from .models import Progress, Task, TaskDraft

WEEKDAYS = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")

MENU_TEXT = (
    "👋 <b>Schedule Task</b>\n"
    "Pengingat kegiatan harian dengan blok waktu per jam.\n\n"
    "Pilih tombol di bawah untuk mulai."
)

HELP_TEXT = (
    "❓ <b>Bantuan</b>\n\n"
    "<b>1. Tambah jadwal</b>\n"
    "Tekan <b>➕ Tambah Jadwal</b>, lalu kirim jam dan nama kegiatan.\n"
    "Contoh:\n"
    "<code>07:00 Ngaji</code>\n"
    "<code>08:00-10:00 Kuliah</code>\n"
    "<code>2026-12-31 09:00-11:00 UTS</code>\n"
    "Jadwal baru otomatis aktif di hari ini saja. Tekan <b>Tiap hari</b> "
    "atau pilih hari lain di layar konfirmasi kalau perlu.\n\n"
    "<b>2. Jawab pengingat</b>\n"
    "✅ Selesai · ⏭️ Lewati · ⏰ Tunda 5 atau 15 menit.\n"
    "Belum dijawab, bot mengingatkan lagi tiap 5 menit.\n\n"
    "<b>3. Lihat hari ini</b>\n"
    "Tekan <b>📅 Hari Ini</b> untuk garis waktu, blok aktif, blok berikutnya, "
    "dan sisa waktu kosong.\n\n"
    "<b>Perintah</b>\n"
    "/today /add /list /batal /help"
)


def esc(text: object) -> str:
    return html.escape(str(text))


def _date_title(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]} {day.year}"


def today_view(db: Database, chat_id: int, at: datetime) -> tuple[bytes, str, types.InlineKeyboardMarkup]:
    """Build today's card image, caption, and action keyboard."""
    day = at.date()
    blocks = engine.day_blocks(db.list_tasks(chat_id), day)
    progress = {task.id: db.get_progress(task.id, day) for task in blocks}
    pending = [task for task in blocks if progress[task.id].status is None]
    image = cards.render_today(blocks, progress, at)
    count = f"{len(blocks)} blok" if blocks else "kosong"
    caption = (
        f"📅 <b>{_date_title(day)}</b> · {at:%H:%M} WIB · {count}\n"
        "Ketuk tombol di bawah untuk menandai selesai atau melewati blok."
    )
    return image, caption, keyboards.today_keyboard(pending, day.isoformat())


def confirm_text(draft: TaskDraft, conflicts: list[Task]) -> str:
    lines = [
        "📝 <b>Konfirmasi jadwal baru</b>",
        "",
        f"🕐 <b>{draft.range_label}</b>  {esc(draft.title)}",
    ]
    if draft.date:
        lines.append(f"📅 Sekali jalan · {draft.date}")
    else:
        only_today = draft.days == 1 << engine.now().weekday()
        suffix = " · hanya hari ini" if only_today else ""
        lines.append(f"📅 {engine.days_label(draft)}{suffix}")
        lines.append("<i>Ketuk nama hari untuk memilih atau melepas.</i>")
    lines.append(
        f"🔔 Diingatkan {draft.pre_min} menit sebelum" if draft.pre_min else "🔕 Tanpa pra-alert"
    )
    for task in conflicts:
        lines.append(f"⚠️ Bentrok dengan <b>{task.range_label}</b> {esc(task.title)}")
    return "\n".join(lines)


def saved_text(task: Task) -> str:
    bell = f"🔔 Diingatkan {task.pre_min} menit sebelum" if task.pre_min else "🔕 Tanpa pra-alert"
    return "\n".join(
        [
            "✅ <b>Jadwal disimpan</b>",
            "",
            f"🕐 <b>{task.range_label}</b>  {esc(task.title)}",
            f"📅 {engine.days_label(task)}",
            bell,
            "",
            "Tekan 📅 Hari Ini untuk melihat garis waktu.",
        ]
    )


def list_view(db: Database, chat_id: int) -> tuple[str, types.InlineKeyboardMarkup]:
    tasks = db.list_tasks(chat_id)
    if not tasks:
        keyboard = types.InlineKeyboardMarkup()
        keyboard.add(keyboards.button("➕ Tambah jadwal", "m:add"))
        return "📋 <b>Semua jadwal</b>\n\nBelum ada jadwal. Tekan tombol di bawah untuk mulai.", keyboard
    lines = ["📋 <b>Semua jadwal</b>", ""]
    for index, task in enumerate(tasks, 1):
        bell = f"🔔 {task.pre_min}m" if task.pre_min else "🔕"
        state = " · ⏸️ dijeda" if not task.active else ""
        lines.append(
            f"{index}. <b>{task.range_label}</b>  {esc(task.title)}\n"
            f"    📅 {engine.days_label(task)} · {bell}{state}"
        )
    lines.extend(["", "<i>Tekan tombol untuk menjeda atau menghapus.</i>"])
    return "\n".join(lines), keyboards.task_list(tasks)


def alert_caption(task: Task, at: datetime, kind: str) -> str:
    title = esc(task.title)
    if kind == "pre":
        remaining = engine.minutes_until(task, at)
        return f"🔔 <b>{remaining} menit lagi</b> · <b>{title}</b>\n🕐 {task.range_label} WIB"
    header = "⏰ <b>Saatnya mulai</b>" if kind == "first" else "🔁 <b>Belum selesai nih</b>"
    return f"{header} · <b>{title}</b>\n🕐 {task.range_label} WIB"


def result_card(title: str, line: str) -> str:
    return f"{line}\n<b>{esc(title)}</b>"


def snooze_card(title: str, minutes: int, until: datetime) -> str:
    return f"⏰ <b>{esc(title)}</b> ditunda {minutes} menit. Diingatkan lagi pukul {until:%H:%M}."


def photo_input(png: bytes) -> types.InputFile:
    """Wrap PNG bytes so TeleBot uploads them as a named multipart file."""
    return types.InputFile(io.BytesIO(png), "schedule-task.png")


def _message_text(message) -> str:
    return message.caption or message.text or ""


def is_today_view(message) -> bool:
    """True when an inline message is the /today card."""
    return _message_text(message).startswith("📅")


def is_list_view(message) -> bool:
    """True when an inline message is the /list manager."""
    return _message_text(message).startswith("📋")
