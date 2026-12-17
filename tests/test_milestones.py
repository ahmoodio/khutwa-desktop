"""Milestones must credit real saved work and never rewrite a student's data."""
import json
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ManualTimer, Schedule, State, ZONE
from progress import BADGES, Progress


def when(day=11):
    return datetime(2026, 12, day, 20, tzinfo=ZONE)


class MilestoneTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "state.json"
        self.schedule = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.state = State(self.path, self.schedule)
        self.progress = Progress(self.schedule, self.state)
        self.tasks = self.progress.study

    def badges(self, day=28):
        return {item["badge"].key: item for item in self.progress.badge_states(when(day))}

    def mark(self, event, day=11):
        self.state.mark(event.id, True, when(day))

    def test_existing_four_completions_are_credited_without_inventing_dates(self):
        self.state.completed.update(e.id for e in self.tasks[:4])
        self.state.save()
        original = self.path.read_bytes()
        badges = self.badges()
        self.assertEqual(len(badges), 24)
        self.assertEqual(len({badge.key for badge in BADGES}), 24)
        self.assertTrue({"first", "three", "seven", "ten", "subject", "half"} <= badges.keys())
        self.assertTrue(badges["first"]["earned"])
        self.assertFalse(badges["five"]["earned"])
        self.assertEqual(badges["five"]["fraction"], .8)
        self.assertFalse(badges["three"]["earned"])
        self.assertEqual(self.state.activity, {})
        self.assertEqual(self.path.read_bytes(), original)

    def test_session_thresholds_and_undo_follow_saved_completions(self):
        for index, event in enumerate(self.tasks[:50], 1):
            self.mark(event)
            if index in (4, 5, 9, 10, 24, 25, 49, 50):
                badges = self.badges()
                for key, threshold in (("five", 5), ("ten", 10), ("twenty_five", 25), ("fifty", 50)):
                    self.assertEqual(badges[key]["earned"], index >= threshold)
        self.state.mark(self.tasks[49].id, False, when())
        self.assertFalse(self.badges()["fifty"]["earned"])
        self.assertTrue(self.badges()["twenty_five"]["earned"])

    def test_weighted_plan_milestones_never_round_up_early(self):
        total = sum(e.minutes for e in self.tasks)
        finished = 0
        for event in self.tasks:
            self.mark(event)
            finished += event.minutes
            badges = self.badges()
            for key, percent in (("quarter", 25), ("half", 50), ("three_quarters", 75), ("plan_complete", 100)):
                self.assertEqual(badges[key]["earned"], finished * 100 >= total * percent)
        self.assertTrue(self.badges()["plan_complete"]["earned"])

    def test_reserve_and_repeated_review_do_not_inflate_plan_progress(self):
        reserve = next(e for e in self.schedule.events if e.kind == "reserve")
        self.mark(reserve)
        self.assertEqual(self.progress.earned_badges(when()), set())
        self.mark(self.tasks[0])
        for _ in range(5):
            self.state.manual = ManualTimer.start(self.tasks[0], when())
            self.state.record_manual_review(when())
        badges = self.badges()
        self.assertTrue(badges["five_reviews"]["earned"])
        self.assertEqual(badges["five"]["value"], 1)
        self.assertFalse(badges["quarter"]["earned"])

    def test_full_day_requires_every_study_session_but_not_breaks_or_reserve(self):
        tasks = [e for e in self.tasks if e.start.day == 11]
        for event in tasks[:-1]:
            self.mark(event, 12)
        self.assertFalse(self.badges()["whole_day"]["earned"])
        self.mark(tasks[-1], 12)
        self.assertTrue(self.badges()["whole_day"]["earned"])
        self.state.mark(tasks[-1].id, False, when(12))
        self.assertFalse(self.badges()["whole_day"]["earned"])

    def test_separate_active_days_are_valued_without_faking_a_streak(self):
        for event, day in zip(self.tasks, (11, 13, 15, 17, 19)):
            self.mark(event, day)
        badges = self.badges(20)
        self.assertTrue(badges["five_days"]["earned"])
        self.assertFalse(badges["five_streak"]["earned"])
        self.assertFalse(badges["three"]["earned"])

    def test_best_streak_keeps_earned_milestone_after_a_later_gap(self):
        for event, day in zip(self.tasks, range(11, 25)):
            self.mark(event, day)
        self.assertTrue(self.badges(24)["fourteen"]["earned"])
        self.assertEqual(self.progress.streak(when(27))["current"], 0)
        self.assertTrue(self.badges(27)["fourteen"]["earned"])

    def test_subject_badges_distinguish_starting_from_finishing(self):
        codes = [code for code in self.schedule.subjects if code != "R"]
        for code in codes:
            self.mark(next(e for e in self.tasks if e.subject == code))
        self.assertTrue(self.badges()["all_subjects_started"]["earned"])
        self.assertFalse(self.badges()["subject"]["earned"])
        for code in codes[:3]:
            for event in self.tasks:
                if event.subject == code:
                    self.mark(event)
        self.assertTrue(self.badges()["three_subjects"]["earned"])

    def test_notes_and_honest_ratings_count_distinct_sessions(self):
        event = self.tasks[0]
        self.state.set_review(event.id, "unset", " \n ")
        self.assertFalse(self.badges()["first_note"]["earned"])
        self.state.set_review(event.id, "difficult", "أحتاج تثبيت الإشارة")
        for _ in range(6):
            self.state.set_review(event.id, "difficult", "أحتاج تثبيت الإشارة")
        self.assertEqual(self.badges()["five_notes"]["value"], 1)
        for other in self.tasks[1:5]:
            self.state.set_review(other.id, "review", "أراجع هذا الجزء")
        badges = self.badges()
        self.assertTrue(badges["five_notes"]["earned"])
        self.assertTrue(badges["five_ratings"]["earned"])
        self.assertFalse(badges["first"]["earned"])

    def test_future_review_does_not_earn_a_milestone_early(self):
        self.mark(self.tasks[0])
        self.state.manual = ManualTimer.start(self.tasks[0], when(12))
        self.state.record_manual_review(when(12))
        self.assertFalse(self.badges(11)["first_review"]["earned"])
        self.assertTrue(self.badges(12)["first_review"]["earned"])

    def test_upgrade_round_trip_preserves_all_state_and_earned_milestones(self):
        for event in self.tasks[:4]:
            self.mark(event)
        self.state.set_review(self.tasks[0].id, "difficult", "ملاحظتي الخاصة\nالإشارة سالبة")
        self.state.manual = ManualTimer.start(self.tasks[1], when())
        self.state.manual.pause(when())
        self.state.data.update(sound=False, notifications=False, background=False,
                               floating_enabled=False, floating_above=False)
        self.state.announced.add("already-shown")
        self.state.save()
        original = json.loads(self.path.read_text())
        earned = self.progress.earned_badges(when())
        restored = State(self.path, self.schedule)
        analytics = Progress(self.schedule, restored)
        self.assertEqual(analytics.earned_badges(when()), earned)
        analytics.badge_states(when())
        restored.save()
        self.assertEqual(json.loads(self.path.read_text()), original)


if __name__ == "__main__":
    unittest.main()
