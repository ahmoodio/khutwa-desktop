import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ManualTimer, Schedule, State, ZONE, date_text
from progress import Progress


def when(day, hour=18):
    return datetime(2026, 12, day, hour, tzinfo=ZONE)


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.json"
        self.schedule = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.state = State(self.path, self.schedule)
        self.progress = Progress(self.schedule, self.state)
        self.tasks = [e for e in self.schedule.events if e.kind == "study"]

    def complete(self, index, day):
        self.state.mark(self.tasks[index].id, True, when(day))

    def test_empty_state_has_no_invented_progress(self):
        data = self.progress.streak(when(11))
        self.assertEqual((data["current"], data["best"], data["today"]), (0, 0, 0))
        self.assertEqual(self.progress.earned_badges(when(11)), set())

    def test_daily_streak_counts_days_not_number_of_tasks(self):
        self.complete(0, 11)
        self.complete(1, 11)
        self.complete(2, 12)
        data = self.progress.streak(when(12, 20))
        self.assertEqual(data["current"], 2)
        self.assertEqual(data["counts"][when(11).date()], 2)

    def test_today_remains_available_without_losing_yesterday(self):
        self.complete(0, 11)
        self.assertEqual(self.progress.streak(when(12, 8))["current"], 1)
        self.assertEqual(self.progress.streak(when(12, 8))["today"], 0)

    def test_missed_study_day_breaks_current_not_personal_best(self):
        for i, day in enumerate((11, 12, 13)):
            self.complete(i, day)
        self.assertEqual(self.progress.streak(when(14, 23))["current"], 3)
        self.assertEqual(self.progress.streak(when(15, 8))["current"], 0)
        self.complete(3, 15)
        self.assertEqual(self.progress.streak(when(15, 20))["current"], 1)
        self.assertEqual(self.progress.streak(when(15, 20))["best"], 3)

    def test_exam_only_day_is_neutral(self):
        for i, day in enumerate((25, 26, 27)):
            self.complete(i, day)
        self.assertEqual(self.progress.streak(when(28))["current"], 3)
        self.assertEqual(self.progress.streak(when(29))["current"], 3)

    def test_makeup_is_recorded_on_actual_day_not_scheduled_day(self):
        event = self.tasks[0]
        self.assertEqual(event.start.day, 11)
        self.state.mark(event.id, True, when(15))
        counts = self.progress.day_counts(when(15, 20))
        self.assertEqual(counts[when(11).date()], 0)
        self.assertEqual(counts[when(15).date()], 1)

    def test_duplicate_confirmation_does_not_move_date_or_increase_count(self):
        self.complete(0, 11)
        original = dict(self.state.activity)
        self.complete(0, 12)
        self.assertEqual(self.state.activity, original)
        self.assertEqual(self.progress.streak(when(12, 20))["today"], 0)

    def test_undo_removes_corresponding_streak_credit(self):
        self.complete(0, 11)
        self.state.mark(self.tasks[0].id, False, when(11, 20))
        self.assertEqual(self.progress.streak(when(11, 21))["current"], 0)
        self.assertEqual(self.progress.total()["done"], 0)

    def test_reserve_alone_does_not_earn_streak(self):
        event = next(e for e in self.schedule.events if e.kind == "reserve")
        self.state.mark(event.id, True, when(13))
        self.assertEqual(self.progress.streak(when(13, 20))["today"], 0)
        self.assertEqual(self.progress.total()["done"], 0)

    def test_local_midnight_uses_muscat_timezone(self):
        utc_instant = datetime(2026, 12, 11, 21, 1, tzinfo=timezone.utc)
        self.state.mark(self.tasks[0].id, True, utc_instant)
        counts = self.progress.day_counts(utc_instant)
        self.assertEqual(counts[when(12).date()], 1)
        self.assertEqual(counts[when(11).date()], 0)

    def test_future_activity_cannot_earn_a_streak_today(self):
        self.complete(0, 12)
        self.assertEqual(self.progress.streak(when(11))["today"], 0)
        self.assertEqual(self.progress.streak(when(11))["current"], 0)

    def test_first_three_day_and_ten_session_badges(self):
        self.complete(0, 11)
        self.assertIn("first", self.progress.earned_badges(when(11, 20)))
        self.complete(1, 12)
        self.complete(2, 13)
        self.assertIn("three", self.progress.earned_badges(when(13, 20)))
        for index in range(3, 10):
            self.complete(index, 13)
        self.assertIn("ten", self.progress.earned_badges(when(13, 20)))

    def test_extra_review_is_explicit_and_deduplicated_across_restart(self):
        self.complete(0, 11)
        self.state.manual = ManualTimer.start(self.tasks[0], when(12))
        self.assertTrue(self.state.record_manual_review(when(12, 19)))
        restored = State(self.path, self.schedule)
        self.assertFalse(restored.record_manual_review(when(12, 20)))
        progress = Progress(self.schedule, restored)
        self.assertEqual(progress.streak(when(12, 21))["current"], 2)
        self.assertEqual(progress.streak(when(12, 21))["today"], 1)
        self.assertEqual(progress.total()["done"], 1)

    def test_study_notes_and_ratings_survive_restart(self):
        event = self.tasks[0]
        self.state.set_review(event.id, "difficult", "أراجع إشارة الجذر في السؤال الثالث")
        restored = State(self.path, self.schedule)
        self.assertEqual(restored.reviews[event.id]["confidence"], "difficult")
        self.assertIn("الجذر", restored.reviews[event.id]["note"])
        self.assertEqual(restored.completed, set())
        self.assertIn(event, [e for e, _ in Progress(self.schedule, restored).revisit(when(11))])

    def test_clearing_weakness_does_not_remove_completion(self):
        event = self.tasks[0]
        self.complete(0, 11)
        self.state.set_review(event.id, "difficult", "ملاحظة")
        self.state.set_review(event.id, "secure", "تمت المراجعة")
        self.assertNotIn(event, [e for e, _ in self.progress.revisit(when(11, 20))])
        self.assertIn(event.id, self.state.completed)

    def test_recovery_avoids_subjects_whose_exam_has_started(self):
        pending = self.progress.revisit(when(21, 14))
        self.assertTrue(pending)
        self.assertNotIn("M", {e.subject for e, _ in pending})
        self.assertNotIn("E", {e.subject for e, _ in pending})
        self.assertEqual(pending[0][0].subject, "C")

    def test_weighted_subject_progress_matches_planned_minutes(self):
        self.complete(0, 11)
        math = self.progress.subjects()["M"]
        self.assertEqual(math["done"], 1)
        self.assertEqual(math["done_minutes"], 50)
        self.assertAlmostEqual(math["fraction"], 50 / 680)
        self.assertEqual(self.progress.subjects()["T"]["minutes"], 390)

    def test_v1_migration_preserves_progress_but_does_not_invent_dates(self):
        old = {"schema_version": 1, "schedule_id": self.schedule.id,
               "completed": [self.tasks[0].id], "sound": False,
               "background": True, "notifications": False, "announced": ["existing"]}
        original = json.dumps(old)
        self.path.write_text(original)
        restored = State(self.path, self.schedule)
        progress = Progress(self.schedule, restored)
        self.assertEqual(progress.total()["done"], 1)
        self.assertEqual(progress.streak(when(11))["current"], 0)
        restored.save()
        self.assertEqual(self.path.with_name("state-before-v2.json").read_text(), original)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["schema_version"], 2)
        self.assertFalse(saved["sound"])
        self.assertFalse(saved["notifications"])
        self.assertEqual(saved["completed"], old["completed"])

    def test_invalid_activity_cannot_create_a_fake_streak(self):
        raw = {"schema_version": 2, "schedule_id": self.schedule.id, "completed": [],
               "activity": {"bad": {"event_id": self.tasks[0].id, "kind": "completion", "at": "2026-12-11T18:00:00"},
                            "missing": {"event_id": "missing", "kind": "review", "at": when(11).isoformat()}}}
        self.path.write_text(json.dumps(raw))
        restored = State(self.path, self.schedule)
        self.assertEqual(restored.activity, {})

    def test_date_labels_remain_correct_after_december(self):
        self.assertIn("يناير", date_text(datetime(2027, 1, 1).date()))


if __name__ == "__main__":
    unittest.main()
