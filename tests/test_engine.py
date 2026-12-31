import io
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from telebot import types

from schedule_task import cards, db as db_module, engine, icons, keyboards, security, views
from schedule_task.db import Database

TEST_KEY = "unit-test-key-0123456789abcdef"
from schedule_task.handlers import Handlers
from schedule_task.models import Progress, Task, TaskDraft
from schedule_task.scheduler import Scheduler


def png_bytes(photo: types.InputFile) -> bytes:
    photo.file.seek(0)
    return photo.file.read()


def make_task(**overrides) -> Task:
    values = {
        "id": 1,
        "chat_id": 1,
        "title": "Ngaji",
        "time": "08:00",
        "end_time": None,
        "days": 127,
        "date": None,
        "pre_min": 10,
        "active": True,
        "created_at": "2025-01-01T00:00:00",
    }
    values.update(overrides)
    return Task(**values)


def at(hour, minute):
    return datetime(2025, 1, 8, hour, minute, tzinfo=engine.TZ)


class ParseInputTests(unittest.TestCase):
    def test_plain_time_defaults_to_today_weekday(self):
        wednesday = date(2025, 1, 8)
        draft = engine.parse_task_input("07:00 Ngaji", today=wednesday)
        self.assertEqual(draft.time, "07:00")
        self.assertIsNone(draft.end_time)
        self.assertEqual(draft.title, "Ngaji")
        self.assertEqual(draft.days, 1 << 2)
        self.assertEqual(draft.pre_min, 10)
        monday = date(2025, 1, 6)
        self.assertEqual(engine.parse_task_input("07:00 Ngaji", today=monday).days, 1 << 0)

    def test_time_range_block(self):
        draft = engine.parse_task_input("08:00-10:00 Kuliah")
        self.assertEqual(draft.time, "08:00")
        self.assertEqual(draft.end_time, "10:00")

    def test_one_off_with_range(self):
        draft = engine.parse_task_input("2026-12-31 09:00-11:00 UTS Rekayasa")
        self.assertEqual(draft.date, "2026-12-31")
        self.assertEqual(draft.range_label, "09:00-11:00")
        self.assertEqual(draft.title, "UTS Rekayasa")

    def test_rejects_end_before_start(self):
        self.assertIsNone(engine.parse_task_input("10:00-08:00 Salah"))

    def test_rejects_invalid_clock_and_date(self):
        self.assertIsNone(engine.parse_task_input("25:00 Salah"))
        self.assertIsNone(engine.parse_task_input("2026-13-01 08:00 Salah"))
        self.assertIsNone(engine.parse_task_input("bukan jadwal"))

    def test_parse_clock_normalizes(self):
        self.assertEqual(engine.parse_clock("7:5"), "07:05")
        with self.assertRaises(ValueError):
            engine.parse_clock("24:00")


class ReminderRuleTests(unittest.TestCase):
    def setUp(self):
        self.task = make_task()

    def test_pre_alert_never_fires_late_when_task_added_near_start(self):
        due = make_task(time="11:05", pre_min=10)
        at_1104 = datetime(2025, 1, 8, 11, 4, tzinfo=engine.TZ)
        due_1105 = datetime(2025, 1, 8, 11, 5, tzinfo=engine.TZ)
        self.assertIsNone(engine.plan_alert(due, Progress(), at_1104))
        self.assertEqual(engine.plan_alert(due, Progress(), due_1105), "alert")

    def test_pre_alert_only_fires_inside_its_exact_window(self):
        task = make_task(time="11:10", pre_min=10)
        self.assertIsNone(engine.plan_alert(task, Progress(), datetime(2025, 1, 8, 10, 59, 59, tzinfo=engine.TZ)))
        self.assertEqual(engine.plan_alert(task, Progress(), datetime(2025, 1, 8, 11, 0, 2, tzinfo=engine.TZ)), "pre")
        self.assertIsNone(engine.plan_alert(task, Progress(), datetime(2025, 1, 8, 11, 3, 0, tzinfo=engine.TZ)))
        self.assertIsNone(engine.plan_alert(task, Progress(), datetime(2025, 1, 8, 11, 9, 59, tzinfo=engine.TZ)))
        self.assertEqual(engine.plan_alert(task, Progress(), datetime(2025, 1, 8, 11, 10, 0, tzinfo=engine.TZ)), "alert")

    def test_remaining_minutes_are_accurate(self):
        task = make_task(time="11:10", pre_min=10)
        self.assertEqual(engine.minutes_until(task, datetime(2025, 1, 8, 11, 0, 2, tzinfo=engine.TZ)), 10)
        self.assertEqual(engine.minutes_until(task, datetime(2025, 1, 8, 11, 8, 0, tzinfo=engine.TZ)), 2)

    def test_pre_alert_once_then_main_alert(self):
        self.assertIsNone(engine.plan_alert(self.task, Progress(), at(7, 49)))
        self.assertEqual(engine.plan_alert(self.task, Progress(), at(7, 50)), "pre")
        self.assertIsNone(engine.plan_alert(self.task, Progress(pre_sent=True), at(7, 55)))
        self.assertEqual(engine.plan_alert(self.task, Progress(pre_sent=True), at(8, 0)), "alert")

    def test_repeats_every_five_minutes_until_acknowledged(self):
        sent = Progress(last_alert=at(8, 0))
        self.assertIsNone(engine.plan_alert(self.task, sent, at(8, 4)))
        self.assertEqual(engine.plan_alert(self.task, sent, at(8, 5)), "alert")
        self.assertIsNone(engine.plan_alert(self.task, Progress(status="done"), at(8, 10)))
        self.assertIsNone(engine.plan_alert(self.task, Progress(status="skipped"), at(8, 10)))

    def test_snooze_waits_until_deadline(self):
        progress = Progress(last_alert=at(8, 0), snooze_until=at(8, 15))
        self.assertIsNone(engine.plan_alert(self.task, progress, at(8, 10)))
        self.assertEqual(engine.plan_alert(self.task, progress, at(8, 15)), "alert")

    def test_paused_and_other_weekday_are_ignored(self):
        self.assertIsNone(engine.plan_alert(make_task(active=False), Progress(), at(8, 0)))
        monday_only = make_task(days=1 << 0)
        self.assertIsNone(engine.plan_alert(monday_only, Progress(), at(8, 0)))

    def test_expired_task_does_not_alert(self):
        self.assertIsNone(engine.plan_alert(self.task, Progress(status="expired"), at(8, 0)))

    def test_one_off_task_matches_date_only(self):
        once = make_task(time="13:00", date="2025-01-08", pre_min=0)
        self.assertEqual(engine.plan_alert(once, Progress(), at(13, 0)), "alert")
        self.assertIsNone(engine.plan_alert(once, Progress(), at(13, 0) + timedelta(days=1)))


class DayLayoutTests(unittest.TestCase):
    def test_day_blocks_and_free_gaps(self):
        blocks = [
            make_task(id=2, time="10:15", end_time="12:00", title="Riset"),
            make_task(id=1, time="08:00", end_time="10:00", title="Kuliah"),
            make_task(id=3, time="13:00", title="Makan"),
            make_task(id=4, time="14:00", title="Libur", active=False),
        ]
        ordered = engine.day_blocks(blocks, at(0, 0).date())
        self.assertEqual([task.id for task in ordered], [1, 2, 3])
        gaps = engine.free_gaps(ordered, at(0, 0).date())
        self.assertEqual(
            [(start.strftime("%H:%M"), end.strftime("%H:%M")) for start, end in gaps],
            [("10:00", "10:15"), ("12:00", "13:00")],
        )
        self.assertEqual(sum(engine.task_duration_minutes(task) for task in ordered), 225)
        self.assertEqual(engine.format_duration(225), "3j 45m")
        self.assertEqual(engine.format_duration(45), "45m")

    def test_overlap_detection(self):
        existing = [make_task(id=1, time="08:00", end_time="10:00", title="Kuliah", days=1)]
        draft = TaskDraft(title="Rapat", time="09:30", end_time="10:30", date=None)
        self.assertEqual([task.id for task in engine.find_overlaps(draft, existing)], [1])
        point = TaskDraft(title="Telp", time="10:00", end_time=None, date=None)
        self.assertEqual(engine.find_overlaps(point, existing), [])
        other_day = TaskDraft(title="Rapat", time="09:30", end_time="10:30", date=None, days=1 << 1)
        self.assertEqual(engine.find_overlaps(other_day, existing), [])

    def test_days_label(self):
        self.assertEqual(engine.days_label(make_task(days=127)), "tiap hari")
        self.assertEqual(engine.days_label(make_task(days=1 << 2)), "Rab")
        self.assertEqual(engine.days_label(make_task(date="2025-01-08")), "2025-01-08")


class CardRenderingTests(unittest.TestCase):
    def assert_png(self, data: bytes, min_height: int) -> None:
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.width, cards.WIDTH)
        self.assertGreaterEqual(image.height, min_height)
        self.assertLess(image.size[1], 2200)

    def test_all_bundled_icons_render(self):
        names = icons.available()
        self.assertIn("sparkles", names)
        for name in names:
            with self.subTest(icon=name):
                glyph = icons.icon(name, 24, (255, 255, 255))
                self.assertEqual(glyph.size, (24, 24))
                self.assertEqual(glyph.mode, "RGBA")
        self.assertTrue((icons.ICON_DIR / "LICENSE").exists())

    def test_welcome_card(self):
        self.assert_png(cards.render_welcome(), 800)

    def test_today_card_with_blocks_and_gaps(self):
        day = at(0, 0).date()
        blocks = [
            make_task(id=1, title="Kuliah Rekayasa Perangkat Lunak", time="08:00", end_time="10:00"),
            make_task(id=2, title="Riset", time="10:15", end_time="12:00"),
        ]
        progress = {1: Progress(status="done"), 2: Progress()}
        self.assert_png(cards.render_today(blocks, progress, at(9, 12)), 900)

    def test_today_card_empty_and_long_titles(self):
        self.assert_png(cards.render_today([], {}, at(9, 0)), 600)
        long_title = "Kegiatan dengan judul yang sangat panjang sekali sampai harus dipotong rapi di kartu"
        blocks = [make_task(id=1, title=long_title, time="08:00", end_time="17:00")]
        self.assert_png(cards.render_today(blocks, {1: Progress()}, at(9, 0)), 700)

    def test_alert_cards_all_kinds(self):
        task = make_task(title="Kuliah", time="08:00", end_time="10:00")
        moments = {"pre": (7, 50), "first": (8, 0), "repeat": (8, 5)}
        for kind, (hour, minute) in moments.items():
            with self.subTest(kind=kind):
                self.assert_png(cards.render_alert(task, at(hour, minute), kind), 700)


class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "secure.db"

    def test_database_file_is_not_plaintext_sqlite(self):
        db = Database(self.path, TEST_KEY)
        db.init_schema()
        db.add_task(1, "Kuliah Rahasia", "08:00", "10:00", 127, None, 10)
        header = self.path.read_bytes()[:16]
        self.assertNotEqual(header, b"SQLite format 3\x00")
        self.assertNotIn(b"Kuliah Rahasia", self.path.read_bytes())
        with self.assertRaises(Exception):
            plain = __import__("sqlite3").connect(str(self.path))
            plain.execute("SELECT name FROM sqlite_master").fetchall()
        self.assertEqual(db.list_tasks(1)[0].title, "Kuliah Rahasia")

    def test_wrong_key_is_rejected(self):
        db = Database(self.path, TEST_KEY)
        db.init_schema()
        wrong = Database(self.path, "wrong-key-0123456789abcdefghijklmnop")
        with self.assertRaises(Exception):
            wrong.list_tasks(1)
        with self.assertRaises(RuntimeError):
            wrong.init_schema()

    def test_legacy_plaintext_database_is_migrated(self):
        plain = __import__("sqlite3").connect(str(self.path))
        plain.executescript(db_module.SCHEMA)
        plain.execute(
            "INSERT INTO tasks(chat_id, title, time, end_time, days, date, pre_min, created_at) VALUES (7, 'Lama', '07:00', NULL, 127, NULL, 10, '2025-01-01')"
        )
        plain.execute("INSERT INTO progress(task_id, date, pre_sent, status) VALUES (1, '2025-01-08', 1, 'done')")
        plain.commit()
        plain.close()
        self.assertEqual(self.path.read_bytes()[:16], b"SQLite format 3\x00")
        db = Database(self.path, TEST_KEY)
        db.init_schema()
        self.assertNotEqual(self.path.read_bytes()[:16], b"SQLite format 3\x00")
        self.assertEqual(db.list_tasks(7)[0].title, "Lama")
        self.assertEqual(db.get_progress(1, date(2025, 1, 8)).status, "done")
        self.assertFalse(self.path.with_name(self.path.name + ".enc").exists())

    def test_key_generator_and_validator(self):
        key = security.generate_key()
        self.assertGreaterEqual(len(key), security.MIN_KEY_LENGTH)
        self.assertNotEqual(key, security.generate_key())
        self.assertEqual(security.validate_key(f"  {key}  "), key)
        with self.assertRaises(ValueError):
            security.validate_key("pendek")
        with self.assertRaises(ValueError):
            Database(self.path, "")

    def test_rekey_rotates_database_key(self):
        db = Database(self.path, TEST_KEY)
        db.init_schema()
        db.add_task(1, "Rahasia", "08:00", None, 1 << 2, None, 10)
        new_key = security.generate_key()
        db.rekey(new_key)
        with self.assertRaises(Exception):
            Database(self.path, TEST_KEY).list_tasks(1)
        self.assertEqual(Database(self.path, new_key).list_tasks(1)[0].title, "Rahasia")

    def test_database_file_permissions(self):
        db = Database(self.path, TEST_KEY)
        db.init_schema()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.photos = []
        self.edits = []
        self.caption_edits = []
        self.media_edits = []
        self.answered = []

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.sent.append((chat_id, text, reply_markup))

    def send_photo(self, chat_id, photo, caption=None, reply_markup=None, parse_mode=None):
        self.photos.append((chat_id, photo, caption, reply_markup))

    def reply_to(self, message, text, **kwargs):
        self.sent.append((message.chat.id, text, None))

    def edit_message_text(self, text, chat_id, message_id, reply_markup=None):
        self.edits.append((chat_id, message_id, text, reply_markup))

    def edit_message_caption(self, caption=None, chat_id=None, message_id=None, reply_markup=None):
        self.caption_edits.append((chat_id, message_id, caption, reply_markup))

    def edit_message_media(self, media, chat_id=None, message_id=None, reply_markup=None):
        self.media_edits.append((chat_id, message_id, media, reply_markup))

    def answer_callback_query(self, cid, text=None, show_alert=False):
        self.answered.append(text)


def message(chat_id, text=None, message_id=1, caption=None, photo=None):
    return SimpleNamespace(
        chat=SimpleNamespace(id=chat_id), text=text, caption=caption, photo=photo, message_id=message_id
    )


def callback(chat_id, data, message_id=1, text=None, caption=None, photo=None):
    return SimpleNamespace(
        id="cb",
        data=data,
        message=message(chat_id, text, message_id, caption, photo),
        from_user=SimpleNamespace(id=chat_id),
    )


class BotFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "bot.db", TEST_KEY)
        self.db.init_schema()
        self.fake = FakeBot()
        self.handlers = Handlers(self.fake, self.db)
        self.chat_id = 12345

    def test_start_sends_welcome_card_and_reply_menu(self):
        self.handlers.cmd_start(message(self.chat_id, "/start"))
        chat_id, photo, caption, markup = self.fake.photos[-1]
        self.assertIsInstance(photo, types.InputFile)
        self.assertTrue(png_bytes(photo).startswith(b"\x89PNG"))
        self.assertIn("Schedule Task", caption)
        labels = [button["text"] for row in markup.keyboard for button in row]
        self.assertIn(keyboards.REPLY_TODAY, labels)
        self.assertIn(keyboards.REPLY_ADD, labels)

    def test_wizard_creates_task_with_range_and_presets(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 08:00-10:00 Kuliah"))
        self.assertIn(self.chat_id, self.handlers.pending)
        self.assertIn("08:00-10:00", self.fake.sent[-1][1])
        self.assertIn("hanya hari ini", self.fake.sent[-1][1])
        self.assertEqual(self.handlers.pending[self.chat_id].days, 1 << engine.now().weekday())
        self.handlers.on_callback(callback(self.chat_id, "wpreset:weekdays"))
        self.assertEqual(self.handlers.pending[self.chat_id].days, 0b0011111)
        self.handlers.on_callback(callback(self.chat_id, "wd:0"))
        self.assertEqual(self.handlers.pending[self.chat_id].days, 0b0011110)
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        tasks = self.db.list_tasks(self.chat_id)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].end_time, "10:00")
        self.assertEqual(tasks[0].days, 0b0011110)

    def test_overdue_task_saved_today_is_marked_expired(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 00:01 Lewat"))
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        task = self.db.list_tasks(self.chat_id)[0]
        self.assertEqual(self.db.get_progress(task.id, engine.now().date()).status, "expired")

    def test_save_requires_at_least_one_day(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 07:00 Ngaji"))
        self.handlers.on_callback(callback(self.chat_id, f"wd:{engine.now().weekday()}"))
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        self.assertEqual(self.db.list_tasks(self.chat_id), [])
        self.assertEqual(self.fake.answered[-1], "Pilih minimal satu hari.")

    def test_cancel_draft(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 07:00 Ngaji"))
        self.handlers.on_callback(callback(self.chat_id, "wc"))
        self.assertNotIn(self.chat_id, self.handlers.pending)
        self.assertIn("Dibatalkan", self.fake.edits[-1][2])

    def test_add_without_args_uses_conversation_text(self):
        self.handlers.cmd_add(message(self.chat_id, "/add"))
        self.handlers.on_text(message(self.chat_id, "bukan format"))
        self.assertIn(self.chat_id, self.handlers.awaiting)
        self.handlers.on_text(message(self.chat_id, "23:59 Tidur"))
        self.assertNotIn(self.chat_id, self.handlers.awaiting)
        self.assertEqual(self.handlers.pending[self.chat_id].time, "23:59")

    def test_reply_menu_buttons_trigger_actions(self):
        self.handlers.on_text(message(self.chat_id, keyboards.REPLY_TODAY))
        self.assertTrue(png_bytes(self.fake.photos[-1][1]).startswith(b"\x89PNG"))
        self.handlers.on_text(message(self.chat_id, keyboards.REPLY_ADD))
        self.assertIn(self.chat_id, self.handlers.awaiting)
        self.handlers.on_text(message(self.chat_id, keyboards.REPLY_LIST))
        self.assertNotIn(self.chat_id, self.handlers.awaiting)
        self.assertIn("Semua jadwal", self.fake.sent[-1][1])

    def test_ack_from_today_card_rerenders_media(self):
        task_id = self.db.add_task(self.chat_id, "Ngaji", "07:00", None, 127, None, 10)
        today = engine.now().date()
        _, caption, _ = views.today_view(self.db, self.chat_id, engine.now())
        self.handlers.on_callback(
            callback(self.chat_id, f"ack:{task_id}:{today.isoformat()}", caption=caption, photo=[object()])
        )
        self.assertEqual(self.db.get_progress(task_id, today).status, "done")
        self.assertEqual(len(self.fake.media_edits), 1)
        media = self.fake.media_edits[0][2]
        self.assertIsInstance(media.media, types.InputFile)
        self.assertTrue(png_bytes(media.media).startswith(b"\x89PNG"))
        self.assertTrue(media.caption.startswith("📅"))

    def test_skip_and_snooze_from_alert_card_edit_caption(self):
        task_id = self.db.add_task(self.chat_id, "Kuliah", "08:00", "10:00", 127, None, 10)
        day = engine.now().date().isoformat()
        alert_caption = "⏰ <b>Saatnya mulai</b> · <b>Kuliah</b>"
        self.handlers.on_callback(
            callback(self.chat_id, f"snz:{task_id}:{day}:15", caption=alert_caption, photo=[object()])
        )
        self.assertIsNotNone(self.db.get_progress(task_id, engine.now().date()).snooze_until)
        self.assertIn("ditunda 15 menit", self.fake.caption_edits[-1][2])
        self.handlers.on_callback(
            callback(self.chat_id, f"skip:{task_id}:{day}", caption=alert_caption, photo=[object()])
        )
        self.assertEqual(self.db.get_progress(task_id, engine.now().date()).status, "skipped")
        self.assertIn("Dilewati", self.fake.caption_edits[-1][2])

    def test_list_toggle_and_delete(self):
        task_id = self.db.add_task(self.chat_id, "Ngaji", "07:00", None, 127, None, 10)
        text, _ = views.list_view(self.db, self.chat_id)
        self.handlers.on_callback(callback(self.chat_id, f"tog:{task_id}", text=text))
        self.assertFalse(self.db.list_tasks(self.chat_id)[0].active)
        self.handlers.on_callback(callback(self.chat_id, f"del:{task_id}", text=text))
        self.assertEqual(self.db.list_tasks(self.chat_id), [])

    def test_unknown_callback_task_is_rejected(self):
        today = engine.now().date().isoformat()
        self.handlers.on_callback(
            callback(self.chat_id, f"ack:999:{today}", caption="⏰ Saatnya", photo=[object()])
        )
        self.assertEqual(self.fake.answered[-1], "Jadwal tidak ditemukan.")

    def test_today_view_caption_keyboard(self):
        day = datetime(2025, 1, 8, 8, 12, tzinfo=engine.TZ)
        self.db.add_task(self.chat_id, "Kuliah", "08:00", "10:00", 127, None, 10)
        self.db.add_task(self.chat_id, "Riset", "10:15", "12:00", 127, None, 10)
        image, caption, keyboard = views.today_view(self.db, self.chat_id, day)
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertIn("Rabu, 8 Jan 2025", caption)
        self.assertIn("2 blok", caption)
        datas = [button.callback_data for row in keyboard.keyboard for button in row]
        self.assertIn("ack:1:2025-01-08", datas)
        self.assertIn("m:today", datas)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "sched.db", TEST_KEY)
        self.db.init_schema()
        self.fake = FakeBot()
        self.scheduler = Scheduler(self.fake, self.db)

    def test_pre_alert_repeat_and_ack_buttons(self):
        self.db.add_task(1, "Kuliah", "08:00", "10:00", 127, None, 10)
        base = datetime(2025, 1, 8, 7, 50, tzinfo=engine.TZ)
        self.assertEqual(self.scheduler.check_once(base), 1)
        self.assertIn("10 menit lagi", self.fake.photos[0][2])
        self.assertTrue(png_bytes(self.fake.photos[0][1]).startswith(b"\x89PNG"))
        self.assertIsNone(self.fake.photos[0][3])
        self.assertEqual(self.scheduler.check_once(base), 0)
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=10)), 1)
        self.assertIn("Saatnya mulai", self.fake.photos[1][2])
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=12)), 0)
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=15)), 1)
        self.assertIn("Belum selesai", self.fake.photos[2][2])
        datas = [button.callback_data for row in self.fake.photos[2][3].keyboard for button in row]
        self.assertIn("ack:1:2025-01-08", datas)
        self.assertIn("snz:1:2025-01-08:15", datas)

    def test_alert_at_1104_for_1105_task_skips_pre_alert(self):
        self.db.add_task(1, "Mandi biar ganteng", "11:05", None, 127, None, 10)
        self.assertEqual(self.scheduler.check_once(datetime(2025, 1, 8, 11, 4, tzinfo=engine.TZ)), 0)
        self.assertEqual(self.fake.photos, [])
        self.assertEqual(self.scheduler.check_once(datetime(2025, 1, 8, 11, 5, tzinfo=engine.TZ)), 1)
        self.assertIn("Saatnya mulai", self.fake.photos[0][2])
        self.assertNotIn("menit lagi", self.fake.photos[0][2])

    def test_send_failure_keeps_progress_for_retry(self):
        class FailingBot(FakeBot):
            def send_photo(self, *args, **kwargs):
                raise RuntimeError("network down")

        self.db.add_task(1, "Kuliah", "08:00", None, 127, None, 0)
        scheduler = Scheduler(FailingBot(), self.db)
        day = datetime(2025, 1, 8, 8, 0, tzinfo=engine.TZ)
        with self.assertLogs("schedule_task.scheduler", level="ERROR"):
            self.assertEqual(scheduler.check_once(day), 0)
        self.assertIsNone(self.db.get_progress(1, day.date()).last_alert)
        self.assertEqual(self.scheduler.check_once(day), 1)


if __name__ == "__main__":
    unittest.main()
