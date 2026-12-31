import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from schedule_task import engine, keyboards, views
from schedule_task.db import Database
from schedule_task.handlers import Handlers
from schedule_task.models import Progress, Task, TaskDraft
from schedule_task.scheduler import Scheduler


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
    def test_plain_time_is_daily_point_task(self):
        draft = engine.parse_task_input("07:00 Ngaji")
        self.assertEqual(draft.time, "07:00")
        self.assertIsNone(draft.end_time)
        self.assertEqual(draft.title, "Ngaji")
        self.assertEqual(draft.days, 127)
        self.assertEqual(draft.pre_min, 10)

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
        self.assertEqual([(start.strftime("%H:%M"), end.strftime("%H:%M")) for start, end in gaps], [("10:00", "10:15"), ("12:00", "13:00")])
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


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edits = []
        self.answered = []

    def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.sent.append((chat_id, text, reply_markup))

    def reply_to(self, message, text, **kwargs):
        self.sent.append((message.chat.id, text, None))

    def edit_message_text(self, text, chat_id, message_id, reply_markup=None):
        self.edits.append((chat_id, message_id, text, reply_markup))

    def answer_callback_query(self, cid, text=None, show_alert=False):
        self.answered.append(text)


def message(chat_id, text, message_id=1):
    return SimpleNamespace(chat=SimpleNamespace(id=chat_id), text=text, message_id=message_id)


def callback(chat_id, data, message_id=1, text=""):
    return SimpleNamespace(
        id="cb",
        data=data,
        message=message(chat_id, text, message_id),
        from_user=SimpleNamespace(id=chat_id),
    )


class BotFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "bot.db")
        self.db.init_schema()
        self.fake = FakeBot()
        self.handlers = Handlers(self.fake, self.db)
        self.chat_id = 12345

    def test_wizard_creates_task_with_range_and_weekday_toggle(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 08:00-10:00 Kuliah"))
        self.assertIn(self.chat_id, self.handlers.pending)
        self.assertIn("08:00-10:00", self.fake.sent[-1][1])
        self.handlers.on_callback(callback(self.chat_id, "wd:0"))
        self.assertEqual(self.handlers.pending[self.chat_id].days, 126)
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        tasks = self.db.list_tasks(self.chat_id)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].end_time, "10:00")
        self.assertEqual(tasks[0].days, 126)

    def test_overdue_task_saved_today_is_marked_expired(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 00:01 Lewat"))
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        task = self.db.list_tasks(self.chat_id)[0]
        self.assertEqual(self.db.get_progress(task.id, engine.now().date()).status, "expired")

    def test_save_requires_at_least_one_day(self):
        self.handlers.cmd_add(message(self.chat_id, "/add 07:00 Ngaji"))
        for index in range(7):
            self.handlers.on_callback(callback(self.chat_id, f"wd:{index}"))
        self.handlers.on_callback(callback(self.chat_id, "ws"))
        self.assertEqual(self.db.list_tasks(self.chat_id), [])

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

    def test_ack_from_today_view_updates_status_and_rerenders(self):
        task_id = self.db.add_task(self.chat_id, "Ngaji", "07:00", None, 127, None, 10)
        today = engine.now().date()
        text, _ = views.today_view(self.db, self.chat_id, engine.now())
        self.handlers.on_callback(callback(self.chat_id, f"ack:{task_id}:{today.isoformat()}", text=text))
        self.assertEqual(self.db.get_progress(task_id, today).status, "done")
        self.assertIn("✅", self.fake.edits[-1][2])

    def test_skip_and_snooze_from_alert_card(self):
        task_id = self.db.add_task(self.chat_id, "Kuliah", "08:00", "10:00", 127, None, 10)
        day = engine.now().date().isoformat()
        self.handlers.on_callback(callback(self.chat_id, f"snz:{task_id}:{day}:15", text="⏰ Saatnya mulai"))
        self.assertIsNotNone(self.db.get_progress(task_id, engine.now().date()).snooze_until)
        self.handlers.on_callback(callback(self.chat_id, f"skip:{task_id}:{day}", text="⏰ Saatnya mulai"))
        self.assertEqual(self.db.get_progress(task_id, engine.now().date()).status, "skipped")

    def test_list_toggle_and_delete(self):
        task_id = self.db.add_task(self.chat_id, "Ngaji", "07:00", None, 127, None, 10)
        text, _ = views.list_view(self.db, self.chat_id)
        self.handlers.on_callback(callback(self.chat_id, f"tog:{task_id}", text=text))
        self.assertFalse(self.db.list_tasks(self.chat_id)[0].active)
        self.handlers.on_callback(callback(self.chat_id, f"del:{task_id}", text=text))
        self.assertEqual(self.db.list_tasks(self.chat_id), [])

    def test_unknown_callback_task_is_rejected(self):
        today = engine.now().date().isoformat()
        self.handlers.on_callback(callback(self.chat_id, f"ack:999:{today}", text="⏰ Saatnya mulai"))
        self.assertEqual(self.fake.answered[-1], "Jadwal tidak ditemukan.")

    def test_today_view_lists_blocks_gaps_and_summary(self):
        day = datetime(2025, 1, 8, 8, 12, tzinfo=engine.TZ)
        self.db.add_task(self.chat_id, "Kuliah", "08:00", "10:00", 127, None, 10)
        self.db.add_task(self.chat_id, "Riset", "10:15", "12:00", 127, None, 10)
        text, keyboard = views.today_view(self.db, self.chat_id, day)
        self.assertIn("▶️ <b>Sekarang</b> 08:00-10:00 Kuliah", text)
        self.assertIn("🟢 <b>Kosong</b> 10:00-10:15 · 15m", text)
        self.assertIn("⏱️ Terpakai 3j 45m · Kosong 15m", text)
        datas = [button.callback_data for row in keyboard.keyboard for button in row]
        self.assertIn("ack:1:2025-01-08", datas)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "sched.db")
        self.db.init_schema()
        self.fake = FakeBot()
        self.scheduler = Scheduler(self.fake, self.db)

    def test_pre_alert_repeat_and_ack_buttons(self):
        self.db.add_task(1, "Kuliah", "08:00", "10:00", 127, None, 10)
        base = datetime(2025, 1, 8, 7, 50, tzinfo=engine.TZ)
        self.assertEqual(self.scheduler.check_once(base), 1)
        self.assertIn("10 menit lagi", self.fake.sent[0][1])
        self.assertEqual(self.scheduler.check_once(base), 0)
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=10)), 1)
        self.assertIn("Saatnya mulai", self.fake.sent[1][1])
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=12)), 0)
        self.assertEqual(self.scheduler.check_once(base + timedelta(minutes=15)), 1)
        self.assertIn("Belum selesai", self.fake.sent[2][1])
        datas = [button.callback_data for row in self.fake.sent[2][2].keyboard for button in row]
        self.assertIn("ack:1:2025-01-08", datas)
        self.assertIn("snz:1:2025-01-08:15", datas)

    def test_send_failure_keeps_progress_for_retry(self):
        class FailingBot(FakeBot):
            def send_message(self, *args, **kwargs):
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
