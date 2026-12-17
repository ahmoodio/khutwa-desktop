"""The December 13 replan keeps identity, honest history, and exam/prayer boundaries."""
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Alerts, ManualTimer, Schedule, State, ZONE
from progress import Progress


class ReplanTests(unittest.TestCase):
    def setUp(self):
        self.old = Schedule(ROOT / "plan-history/schedule-before-dec13.json")
        self.new = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.json"

    def test_original_tasks_retain_identity_content_and_minutes(self):
        self.assertEqual(self.old.id, self.new.id)
        for old in self.old.events:
            if not old.is_work and old.kind != "exam":
                continue
            new = self.new.by_id[old.id]
            for attr in ("kind", "subject", "title", "pages", "target", "task_id", "minutes"):
                self.assertEqual(getattr(old, attr), getattr(new, attr), (old.id, attr))
        self.assertEqual(self.old.on(date(2026, 12, 11)), self.new.on(date(2026, 12, 11)))
        self.assertEqual([e for e in self.old.events if e.kind == "exam"],
                         [e for e in self.new.events if e.kind == "exam"])

    def test_saturday_backlog_moves_to_first_two_days(self):
        backlog = [e for e in self.old.on(date(2026, 12, 12)) if e.is_work]
        self.assertTrue(backlog)
        for event in backlog:
            self.assertIn(self.new.by_id[event.id].start.day, (13, 14))
        self.assertEqual(self.new.on(date(2026, 12, 12)), ())
        for subject in ("M", "P", "C", "T", "W", "E"):
            old_order = [e.id for e in self.old.events if e.is_work and e.subject == subject and e.task_id[-1:].isdigit()]
            new_order = [e.id for e in self.new.events if e.is_work and e.subject == subject and not e.review_only and e.task_id[-1:].isdigit()]
            self.assertEqual(old_order, new_order, subject)

    def test_availability_exams_and_provisional_wednesday(self):
        for day in range(13, 28):
            events = self.new.on(date(2026, 12, day))
            work = [e for e in events if e.is_work]
            has_exam = any(e.kind == "exam" for e in events)
            expected = (16, 0) if day == 13 else (13, 15) if has_exam else (8, 0)
            self.assertEqual((work[0].start.hour, work[0].start.minute), expected)
            self.assertEqual((events[-1].end.hour, events[-1].end.minute), (21, 0))
            self.assertLessEqual(sum(e.minutes for e in work), 405)
        self.assertIn("لم يُحدد", self.new.data["day_notes"]["2026-12-16"])
        self.assertFalse(any("حصة" in e.title for e in self.new.events))

    def test_prayer_windows_are_free_throughout_remaining_plan(self):
        # Broad protected windows include the researched Seeb December adhan range.
        for day in range(13, 28):
            study = [e for e in self.new.on(date(2026, 12, day)) if e.is_work]
            for hour, minute, duration in ((12, 0, 30), (15, 0, 30), (17, 20, 30), (18, 35, 30)):
                start = datetime(2026, 12, day, hour, minute, tzinfo=ZONE)
                end = start + timedelta(minutes=duration)
                self.assertFalse(any(e.start < end and e.end > start for e in study), (day, hour))
        for day in (18, 25):
            self.assertFalse(any(e.is_work and 11 <= e.start.hour < 13 for e in self.new.on(date(2026, 12, day))))

    def test_round_trip_keeps_completed_history_notes_settings_and_manual_timer(self):
        before = State(self.path, self.old)
        for event in self.old.on(date(2026, 12, 11)):
            if event.is_work:
                before.mark(event.id, True, event.end)
        moved = next(e for e in self.old.on(date(2026, 12, 12)) if e.kind == "study")
        before.set_review(moved.id, "difficult", "ملاحظة تجريبية لحفظ ارتباطها بالمهمة المنقولة")
        now = datetime(2026, 12, 12, 20, tzinfo=ZONE)
        before.manual = ManualTimer.start(moved, now)
        before.manual.pause(now + timedelta(minutes=5))
        before.data.update(sound=False, floating_above=False, floating_enabled=True)
        before.announced.update((moved.id + ":start", "old-break:soon"))
        before.save()
        saved = json.loads(self.path.read_text())
        after = State(self.path, self.new)
        after.save()
        self.assertEqual(saved, json.loads(self.path.read_text()))
        a, b = Progress(self.old, before), Progress(self.new, after)
        self.assertEqual(a.total(), b.total())
        self.assertEqual(a.subjects(), b.subjects())
        self.assertEqual(a.streak(now), b.streak(now))
        self.assertEqual(a.earned_badges(now), b.earned_badges(now))
        self.assertEqual(b.streak(now + timedelta(days=1))["current"], 0)
        self.assertEqual(b.streak(now + timedelta(days=1))["best"], 1)

    def test_extra_review_counts_for_day_streak_and_badges_without_doubling_coverage(self):
        state = State(self.path, self.new)
        progress = Progress(self.new, state)
        event = next(e for e in self.new.events if e.review_only)
        original = progress.total(), progress.subjects()
        state.mark(event.id, True, event.end)
        self.assertEqual((progress.total(), progress.subjects()), original)
        self.assertEqual(progress.day(event.start.date(), event.end)["done"], 1)
        self.assertEqual(progress.streak(event.end)["today"], 1)
        self.assertIn("first_review", progress.earned_badges(event.end))
        self.assertIn("first", progress.earned_badges(event.end))
        state.mark(event.id, False, event.end)
        self.assertEqual(progress.streak(event.end)["today"], 0)

    def test_rescheduled_notification_is_new_and_deduplicates_after_restart(self):
        old = next(e for e in self.old.on(date(2026, 12, 12)) if e.kind == "study")
        state = State(self.path, self.new)
        state.announced.update((old.id + ":start", Alerts.key(old, "start")))
        state.save()
        moved = self.new.by_id[old.id]
        notices = Alerts(self.new, state).poll(moved.start)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0].key, Alerts.key(moved, "start"))
        restored = State(self.path, self.new)
        self.assertEqual(Alerts(self.new, restored).poll(moved.start + timedelta(seconds=10)), [])
        self.assertIn(old.id + ":start", restored.announced)


if __name__ == "__main__":
    unittest.main()
