from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import ManualTimer, Schedule, State, ZONE
from floating_model import snapshot, session_command
from progress import Progress


def at(value):
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


class FloatingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.json"
        self.schedule = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.state = State(self.path, self.schedule)
        self.now = at("2026-12-11T13:30:00")

    def test_float_matches_current_schedule_and_page_range(self):
        view = snapshot(self.schedule, self.state, self.now)
        self.assertEqual(view["timer"], "35:00")
        self.assertEqual(view["subject"], "الرياضيات المتقدمة")
        self.assertEqual(view["pages"], "ص ١٩–٣٣")
        self.assertTrue(view["can_complete"])
        self.assertFalse(view["can_pause"])

    def test_break_disables_study_actions(self):
        view = snapshot(self.schedule, self.state, at("2026-12-11T15:00:00"))
        self.assertEqual(view["kind"], "break")
        self.assertEqual(view["timer"], "50:00")
        self.assertFalse(view["has_work"])
        self.assertIn("الكيمياء", view["next"])

    def test_waiting_and_final_state_are_clear(self):
        view = snapshot(self.schedule, self.state, at("2026-12-11T12:15:00"))
        self.assertEqual(view["kind"], "waiting")
        self.assertEqual(view["timer"], "01:00:00")
        self.assertFalse(view["can_complete"])
        last = snapshot(self.schedule, self.state, at("2026-12-28T13:00:00"))
        self.assertEqual(last["kind"], "finished")
        self.assertEqual(last["timer"], "00:00")

    def test_completion_uses_same_state_and_updates_streak(self):
        view = snapshot(self.schedule, self.state, self.now)
        ok, _ = session_command(self.schedule, self.state, self.now, "complete", view["token"])
        self.assertTrue(ok)
        self.assertIn("2026-12-11-M1", self.state.completed)
        refreshed = snapshot(self.schedule, self.state, self.now)
        self.assertFalse(refreshed["can_complete"])
        self.assertEqual(refreshed["streak"], "1")
        self.assertTrue(refreshed["secured_today"])

    def test_old_button_cannot_mark_the_next_subject_complete(self):
        old = snapshot(self.schedule, self.state, self.now)
        later = at("2026-12-11T14:15:00")
        ok, _ = session_command(self.schedule, self.state, later, "complete", old["token"])
        self.assertFalse(ok)
        self.assertEqual(self.state.completed, set())

    def test_completion_is_idempotent(self):
        view = snapshot(self.schedule, self.state, self.now)
        session_command(self.schedule, self.state, self.now, "complete", view["token"])
        ok, _ = session_command(self.schedule, self.state, self.now, "complete", view["token"])
        self.assertFalse(ok)
        self.assertEqual(len(self.state.activity), 1)

    def test_pause_resume_updates_manual_and_survives_restart(self):
        event = self.schedule.by_id["2026-12-11-M1"]
        self.state.manual = ManualTimer.start(event, self.now)
        after = self.now + timedelta(minutes=3)
        view = snapshot(self.schedule, self.state, after)
        ok, _ = session_command(self.schedule, self.state, after, "pause", view["token"])
        self.assertTrue(ok)
        self.assertEqual(snapshot(self.schedule, self.state, after)["pause_label"], "استئناف")
        restored = State(self.path, self.schedule)
        self.assertTrue(restored.manual.paused)
        self.assertEqual(restored.manual.remaining(after), 47*60)
        session_command(self.schedule, restored, after, "pause", view["token"])
        self.assertFalse(restored.manual.paused)

    def test_manual_review_does_not_double_plan_progress(self):
        event = self.schedule.by_id["2026-12-11-M1"]
        self.state.mark(event.id, True, self.now)
        self.state.manual = ManualTimer.start(event, self.now + timedelta(days=1))
        now = self.now + timedelta(days=1, hours=1)
        view = snapshot(self.schedule, self.state, now)
        self.assertEqual(view["complete_label"], "سجّل مراجعة إضافية")
        self.assertTrue(session_command(self.schedule, self.state, now, "complete", view["token"])[0])
        self.assertEqual(Progress(self.schedule, self.state).total()["done"], 1)
        self.assertEqual(Progress(self.schedule, self.state).streak(now)["current"], 2)
        self.assertFalse(snapshot(self.schedule, self.state, now)["can_complete"])

    def test_pinning_preferences_persist_without_touching_progress(self):
        self.state.data["floating_enabled"] = True
        self.state.data["floating_above"] = False
        self.state.save()
        restored = State(self.path, self.schedule)
        view = snapshot(self.schedule, restored, self.now, dark=False)
        self.assertTrue(view["enabled"])
        self.assertFalse(view["above"])
        self.assertFalse(view["dark"])
        self.assertEqual(restored.completed, set())

    def test_invalid_or_nonsession_commands_do_not_mutate(self):
        view = snapshot(self.schedule, self.state, self.now)
        self.assertFalse(session_command(self.schedule, self.state, self.now, "delete", view["token"])[0])
        self.assertFalse(session_command(self.schedule, self.state, self.now, "pause", view["token"])[0])
        self.assertEqual(self.state.completed, set())


if __name__ == "__main__":
    unittest.main()
