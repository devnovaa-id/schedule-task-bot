"""Pillow rendering for the bot's visual cards.

Each function returns PNG bytes ready for ``send_photo``. The module is pure:
no database access and no Telegram calls, so cards can be rendered in tests.
"""

from __future__ import annotations

import io
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import engine, icons
from .models import STATUS_DONE, STATUS_EXPIRED, STATUS_SKIPPED, Progress, Task

WIDTH = 1080
PADDING = 56

WEEKDAYS = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
MONTHS = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)

INK = (13, 17, 38)
INK_BOTTOM = (25, 20, 64)
PANEL = (25, 33, 56)
PANEL_ACTIVE = (33, 41, 78)
BORDER = (45, 55, 85)
TEXT = (248, 250, 252)
MUTED = (148, 163, 184)
SOFT = (203, 213, 225)
ACCENT = (167, 139, 250)
CYAN = (103, 232, 249)
GREEN = (110, 231, 183)
AMBER = (252, 211, 77)
ROSE = (253, 164, 175)

_STATUS_STYLE = {
    STATUS_DONE: ("SELESAI", (16, 60, 45), GREEN, "circle-check", GREEN),
    STATUS_SKIPPED: ("DILEWATI", (51, 65, 85), SOFT, "skip-forward", (148, 163, 184)),
    STATUS_EXPIRED: ("TERLEWAT", (80, 53, 10), AMBER, "siren", AMBER),
}


@lru_cache(maxsize=8)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    return tuple(int(a + (b - a) * ratio) for a, b in zip(first, second))


def _canvas(height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    image = Image.new("RGB", (WIDTH, height), top)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        draw.line([(0, y), (WIDTH, y)], fill=_mix(top, bottom, y / max(1, height - 1)))
    glow = Image.new("RGBA", (WIDTH, height), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((WIDTH - 380, -260, WIDTH + 220, 340), fill=(124, 92, 255, 70))
    glow_draw.ellipse((-260, height - 340, 360, height + 240), fill=(34, 211, 238, 40))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    return Image.alpha_composite(image.convert("RGBA"), glow).convert("RGB")


def _paste_icon(
    image: Image.Image,
    name: str,
    size: int,
    color: tuple[int, int, int],
    x: int,
    y: int,
) -> None:
    glyph = icons.icon(name, size, color)
    image.paste(glyph, (x, y), glyph)


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    return int(draw.textlength(text, font=font))


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    if _text_width(draw, text, font) <= max_width:
        return text
    truncated = text
    while truncated and _text_width(draw, truncated + "…", font) > max_width:
        truncated = truncated[:-1]
    return truncated.rstrip() + "…"


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    index = 0
    while index < len(words):
        trial = f"{current} {words[index]}".strip()
        if _text_width(draw, trial, font) <= max_width or not current:
            current = trial
            index += 1
            continue
        lines.append(current)
        current = ""
        if len(lines) == max_lines:
            rest = " ".join(words[index:])
            lines[-1] = _fit(draw, f"{lines[-1]} {rest}", font, max_width)
            return lines
    if current:
        lines.append(current)
    return [_fit(draw, line, font, max_width) for line in lines[:max_lines]]

def _pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    cy: int,
    text: str,
    font,
    fg: tuple[int, int, int],
    bg: tuple[int, int, int],
    pad_x: int = 20,
    pad_y: int = 11,
) -> int:
    width = _text_width(draw, text, font) + pad_x * 2
    height = font.size + pad_y * 2
    draw.rounded_rectangle((x, cy - height // 2, x + width, cy + height // 2), radius=height // 2, fill=bg)
    draw.text((x + width // 2, cy), text, font=font, fill=fg, anchor="mm")
    return width


def _brand_header(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    at: datetime,
    accent: tuple[int, int, int],
    icon_name: str,
) -> None:
    _paste_icon(image, icon_name, 32, accent, PADDING, PADDING - 4)
    draw.text((PADDING + 46, PADDING + 12), "SCHEDULE TASK", font=_font(26, True), fill=accent, anchor="lm")
    clock = f"{at:%H:%M} WIB"
    font = _font(26, True)
    width = _text_width(draw, clock, font) + 40
    draw.rounded_rectangle(
        (WIDTH - PADDING - width, PADDING - 8, WIDTH - PADDING, PADDING + 34),
        radius=21,
        fill=(255, 255, 255),
    )
    draw.text((WIDTH - PADDING - width // 2, PADDING + 13), clock, font=font, fill=(15, 23, 42), anchor="mm")


def _full_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]} {day.year}"


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _status_for(
    task: Task, progress: Progress, due: datetime, at: datetime, active: bool
) -> tuple[str, tuple, tuple, str, tuple]:
    if progress.status in _STATUS_STYLE:
        return _STATUS_STYLE[progress.status]
    if active:
        return ("AKTIF", (12, 74, 90), CYAN, "play", CYAN)
    if due <= at:
        return ("TERLAMBAT", (80, 25, 45), ROSE, "siren", ROSE)
    return ("NANTI", (46, 36, 90), (196, 181, 253), "clock", (196, 181, 253))


def _timeline_items(blocks: list[Task], day: date) -> list[tuple]:
    gaps = engine.free_gaps(blocks, day)
    gap_map = {start: end for start, end in gaps}
    items: list[tuple] = []
    for block in blocks:
        items.append(("block", block))
        finish = engine.end_dt(block, day) or engine.due_dt(block, day)
        if finish in gap_map:
            items.append(("gap", finish, gap_map[finish]))
    return items


def render_today(blocks: list[Task], progress: dict[int, Progress], at: datetime) -> bytes:
    """Render the daily timeline card."""
    day = at.date()
    items = _timeline_items(blocks, day)
    timeline_top = 470
    items_height = sum(124 if item[0] == "block" else 54 for item in items)
    footer_top = timeline_top + items_height + 20
    height = footer_top + 104 + 56
    if not blocks:
        height = 760

    image = _canvas(height, INK, INK_BOTTOM)
    draw = ImageDraw.Draw(image)
    _brand_header(image, draw, at, ACCENT, "calendar-check")
    draw.text((PADDING, 118), _full_date(day), font=_font(46, True), fill=TEXT, anchor="la")

    if not blocks:
        draw.rounded_rectangle((PADDING, 240, WIDTH - PADDING, 590), radius=32, fill=PANEL, outline=BORDER, width=2)
        _paste_icon(image, "calendar-x", 84, ACCENT, (WIDTH - 84) // 2, 278)
        draw.text((WIDTH // 2, 420), "Belum ada jadwal hari ini", font=_font(44, True), fill=TEXT, anchor="mm")
        draw.text(
            (WIDTH // 2, 492),
            "Tekan tombol Tambah Jadwal untuk mulai.",
            font=_font(30),
            fill=MUTED,
            anchor="mm",
        )
        return _png(image)

    pending = [task for task in blocks if progress[task.id].status is None]
    active = next(
        (task for task in pending if task.end_time and engine.due_dt(task, day) <= at < engine.end_dt(task, day)),
        None,
    )
    upcoming = [task for task in pending if engine.due_dt(task, day) > at]
    following = upcoming[0] if upcoming else None

    card_gap = 16
    card_width = (WIDTH - PADDING * 2 - card_gap) // 2
    summary_top, summary_bottom = 206, 382
    for index, (title, title_icon, task, extra) in enumerate(
        (
            ("SEKARANG", "play", active, None),
            (
                "BERIKUTNYA",
                "clock",
                following,
                engine.format_duration(int((engine.due_dt(following, day) - at).total_seconds() // 60)) + " lagi"
                if following
                else None,
            ),
        )
    ):
        left = PADDING + index * (card_width + card_gap)
        right = left + card_width
        draw.rounded_rectangle(
            (left, summary_top, right, summary_bottom), radius=28, fill=PANEL, outline=BORDER, width=2
        )
        _paste_icon(image, title_icon, 22, ACCENT, left + 28, summary_top + 20)
        draw.text((left + 58, summary_top + 26), title, font=_font(23, True), fill=ACCENT, anchor="la")
        if task:
            title_font = _font(31, True)
            title_line = _fit(draw, task.title, title_font, card_width - 56)
            draw.text((left + 28, summary_top + 70), title_line, font=title_font, fill=TEXT, anchor="la")
            detail = task.range_label + (f" · {extra}" if extra else "")
            detail_font = _font(24)
            draw.text((left + 28, summary_top + 122), _fit(draw, detail, detail_font, card_width - 56), font=detail_font, fill=SOFT, anchor="la")
        elif index == 1 and following is None and pending:
            draw.text((left + 28, summary_top + 78), "Tidak ada blok berikutnya", font=_font(27, True), fill=SOFT, anchor="la")
            draw.text((left + 28, summary_top + 122), "Sisa hari ini bebas.", font=_font(24), fill=MUTED, anchor="la")
        else:
            draw.text((left + 28, summary_top + 78), "Tidak ada blok aktif" if index == 0 else "Belum ada jadwal", font=_font(27, True), fill=SOFT, anchor="la")
            draw.text((left + 28, summary_top + 122), "Waktu bebas." if index == 0 else "Tekan Tambah Jadwal.", font=_font(24), fill=MUTED, anchor="la")

    _paste_icon(image, "layout-list", 24, MUTED, PADDING, 412)
    draw.text((PADDING + 34, 424), "GARIS WAKTU", font=_font(23, True), fill=MUTED, anchor="la")
    count_label = f"{len(blocks)} blok"
    count_font = _font(22, True)
    _pill(
        draw,
        WIDTH - PADDING - (_text_width(draw, count_label, count_font) + 36),
        434,
        count_label,
        count_font,
        SOFT,
        (35, 43, 70),
        pad_x=18,
        pad_y=8,
    )

    y = timeline_top
    for item in items:
        if item[0] == "gap":
            _, start, end = item
            minutes = int((end - start).total_seconds() // 60)
            label = f"Kosong {start:%H:%M}–{end:%H:%M} · {engine.format_duration(minutes)}"
            _paste_icon(image, "coffee", 24, (52, 211, 153), PADDING + 22, y + 9)
            draw.text((PADDING + 58, y + 21), label, font=_font(25), fill=MUTED, anchor="lm")
            y += 54
            continue
        task = item[1]
        progress_row = progress[task.id]
        due = engine.due_dt(task, day)
        is_active = active is not None and task.id == active.id
        style_label, style_bg, style_fg, style_icon, icon_color = _status_for(
            task, progress_row, due, at, is_active
        )
        fill = PANEL_ACTIVE if is_active else PANEL
        outline = (34, 211, 238) if is_active else BORDER
        draw.rounded_rectangle((PADDING, y, WIDTH - PADDING, y + 110), radius=26, fill=fill, outline=outline, width=2)
        _paste_icon(image, style_icon, 36, icon_color, PADDING + 22, y + 37)
        draw.text(
            (PADDING + 72, y + 55),
            task.range_label,
            font=_font(31, True),
            fill=style_fg if progress_row.status else TEXT,
            anchor="lm",
        )
        pill_font = _font(20, True)
        pill_width = _text_width(draw, style_label, pill_font) + 36
        pill_x = WIDTH - PADDING - 22 - pill_width
        _pill(draw, pill_x, y + 55, style_label, pill_font, style_fg, style_bg, pad_x=18, pad_y=9)
        title_x = PADDING + 72 + 242
        title_width = pill_x - title_x - 20
        title_font = _font(29, True if is_active else False)
        lines = _wrap(draw, task.title, title_font, max(80, title_width), max_lines=2)
        line_height = 36
        start_y = y + 55 - ((len(lines) - 1) * line_height) // 2
        for line_index, line in enumerate(lines):
            draw.text((title_x, start_y + line_index * line_height), line, font=title_font, fill=TEXT if progress_row.status is None else SOFT, anchor="lm")
        y += 124

    draw.rounded_rectangle((PADDING, footer_top, WIDTH - PADDING, footer_top + 104), radius=28, fill=PANEL, outline=BORDER, width=2)
    used = sum(engine.task_duration_minutes(task) for task in blocks)
    free = sum(int((end - start).total_seconds() // 60) for start, end in engine.free_gaps(blocks, day))
    _paste_icon(image, "hourglass", 26, ACCENT, PADDING + 26, footer_top + 39)
    draw.text((PADDING + 62, footer_top + 52), f"Terpakai {engine.format_duration(used)}", font=_font(29, True), fill=TEXT, anchor="lm")
    free_label = f"Kosong {engine.format_duration(free)}"
    free_font = _font(29, True)
    free_x = WIDTH - PADDING - 30 - _text_width(draw, free_label, free_font)
    _paste_icon(image, "coffee", 26, (52, 211, 153), free_x - 40, footer_top + 39)
    draw.text((free_x, footer_top + 52), free_label, font=free_font, fill=TEXT, anchor="lm")
    return _png(image)


_ALERT_THEMES = {
    "pre": {
        "top": (40, 28, 8),
        "bottom": (74, 47, 10),
        "accent": (251, 191, 36),
        "icon": "bell",
    },
    "first": {
        "top": (18, 16, 44),
        "bottom": (40, 28, 88),
        "accent": (167, 139, 250),
        "icon": "alarm-clock",
    },
    "repeat": {
        "top": (42, 12, 24),
        "bottom": (76, 20, 38),
        "accent": (251, 113, 133),
        "icon": "repeat",
    },
}

_HEADS = {
    "first": "WAKTUNYA MULAI",
    "repeat": "BELUM SELESAI?",
}


def render_alert(task: Task, at: datetime, kind: str) -> bytes:
    """Render one reminder card. ``kind`` is ``pre``, ``first``, or ``repeat``."""
    theme = _ALERT_THEMES[kind]
    accent = theme["accent"]
    height = 780
    image = _canvas(height, theme["top"], theme["bottom"])
    draw = ImageDraw.Draw(image)
    _brand_header(image, draw, at, accent, theme["icon"])

    badge_x = WIDTH - PADDING - 108
    draw.rounded_rectangle(
        (badge_x, 124, WIDTH - PADDING, 232),
        radius=28,
        fill=_mix(theme["bottom"], accent, 0.2),
        outline=_mix(theme["bottom"], accent, 0.5),
        width=2,
    )
    _paste_icon(image, theme["icon"], 60, accent, badge_x + 24, 148)

    if kind == "pre":
        remaining = engine.minutes_until(task, at)
        heading = f"{remaining} MENIT LAGI"
    else:
        heading = _HEADS[kind]
    heading_font = _font(70, True)
    heading = _fit(draw, heading, heading_font, badge_x - PADDING - 28)
    draw.text((PADDING, 142), heading, font=heading_font, fill=accent, anchor="la")
    title_font = _font(58, True)
    title_lines = _wrap(draw, task.title, title_font, WIDTH - PADDING * 2, max_lines=2)
    title_y = 262
    for line in title_lines:
        draw.text((PADDING, title_y), line, font=title_font, fill=TEXT, anchor="la")
        title_y += 70

    range_font = _font(44, True)
    draw.text((PADDING, 432), task.range_label, font=range_font, fill=SOFT, anchor="la")
    draw.line((PADDING, 512, WIDTH - PADDING, 512), fill=_mix(theme["top"], accent, 0.25), width=2)

    if kind == "pre":
        message = f"Bersiap. Kegiatan dimulai {engine.minutes_until(task, at)} menit lagi."
    elif kind == "first":
        message = "Sudah waktunya mulai. Tekan Selesai kalau beres, atau Tunda kalau perlu waktu."
    else:
        message = "Belum ditekan selesai. Bot mengingatkan lagi 5 menit lagi."
    message_font = _font(29)
    for line_index, line in enumerate(_wrap(draw, message, message_font, WIDTH - PADDING * 2, max_lines=2)):
        draw.text((PADDING, 544 + line_index * 40), line, font=message_font, fill=SOFT, anchor="la")

    bar_top = 664
    if task.end_time and kind != "pre":
        start = engine.due_dt(task, at.date())
        finish = engine.end_dt(task, at.date())
        total = max(1, (finish - start).total_seconds())
        ratio = min(1.0, max(0.0, (at - start).total_seconds() / total))
        remaining = max(0, int((finish - max(at, start)).total_seconds() // 60))
        _paste_icon(image, "timer", 22, SOFT, PADDING, bar_top - 19)
        draw.text((PADDING + 30, bar_top - 8), f"Blok berjalan · sisa {engine.format_duration(remaining)}", font=_font(23, True), fill=SOFT, anchor="lm")
        draw.rounded_rectangle((PADDING, bar_top + 18, WIDTH - PADDING, bar_top + 36), radius=9, fill=_mix(theme["bottom"], accent, 0.22))
        if ratio > 0:
            draw.rounded_rectangle(
                (PADDING, bar_top + 18, PADDING + max(18, int((WIDTH - PADDING * 2) * ratio)), bar_top + 36),
                radius=9,
                fill=accent,
            )
    else:
        draw.rounded_rectangle((PADDING, bar_top + 18, WIDTH - PADDING, bar_top + 36), radius=9, fill=_mix(theme["bottom"], accent, 0.22))

    draw.text((PADDING, height - 46), "Pilih tombol di bawah untuk menjawab.", font=_font(23), fill=MUTED, anchor="lm")
    return _png(image)


def render_welcome() -> bytes:
    """Render the start banner."""
    height = 1040
    image = _canvas(height, INK, INK_BOTTOM)
    draw = ImageDraw.Draw(image)
    _paste_icon(image, "sparkles", 34, ACCENT, PADDING, 52)
    draw.text((PADDING + 46, 70), "SCHEDULE TASK", font=_font(28, True), fill=ACCENT, anchor="la")
    draw.text((PADDING, 136), "Atur harimu,", font=_font(80, True), fill=TEXT, anchor="la")
    draw.text((PADDING, 230), "satu blok demi", font=_font(80, True), fill=TEXT, anchor="la")
    draw.text((PADDING, 324), "satu blok.", font=_font(80, True), fill=ACCENT, anchor="la")
    draw.rounded_rectangle(
        (PADDING, 452, WIDTH - PADDING, 536), radius=24, fill=_mix(PANEL, ACCENT, 0.12), outline=_mix(BORDER, ACCENT, 0.4), width=2
    )
    draw.text(
        (PADDING + 28, 494),
        "Pengingat kegiatan harian untuk jadwal yang padat.",
        font=_font(29),
        fill=SOFT,
        anchor="lm",
    )

    features = (
        ("Blok waktu per jam", "Isi jam mulai dan selesai, bot menjaga ritmenya.", ACCENT, "calendar-clock"),
        ("Pengingat aktif", "Diulang tiap 5 menit sampai kamu tekan Selesai.", CYAN, "bell-ring"),
        ("Garis waktu harian", "Lihat blok aktif, berikutnya, dan waktu kosong.", GREEN, "layout-list"),
    )
    y = 566
    for title, subtitle, color, feature_icon in features:
        draw.rounded_rectangle((PADDING, y, WIDTH - PADDING, y + 108), radius=26, fill=PANEL, outline=BORDER, width=2)
        draw.rounded_rectangle(
            (PADDING + 26, y + 22, PADDING + 90, y + 86),
            radius=18,
            fill=_mix(PANEL, color, 0.22),
            outline=_mix(BORDER, color, 0.5),
            width=2,
        )
        _paste_icon(image, feature_icon, 36, color, PADDING + 40, y + 36)
        draw.text((PADDING + 112, y + 34), title, font=_font(31, True), fill=TEXT, anchor="lm")
        draw.text((PADDING + 112, y + 74), subtitle, font=_font(24), fill=MUTED, anchor="lm")
        y += 124

    draw.text((PADDING, height - 46), "Mulai dari tombol di bawah ini.", font=_font(25), fill=MUTED, anchor="lm")
    return _png(image)
