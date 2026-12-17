import json
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
import tempfile
import unittest
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Alerts, ManualTimer, Schedule, State, ZONE, countdown


def at(value):
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


class ScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schedule = Schedule(ROOT / "plan-history/schedule-before-dec14.json")

    def test_scope_and_it_hours(self):
        events = self.schedule.events
        self.assertEqual(sum(e.minutes for e in events if e.is_work), 4725)
        self.assertEqual(sum(e.minutes for e in events if e.kind == "reserve"), 70)
        self.assertEqual(sum(e.minutes for e in events if e.kind == "study" and e.subject == "T"), 435)
        self.assertEqual(sum(e.minutes for e in events if e.kind == "study" and e.subject == "T" and not e.review_only), 390)
        self.assertEqual(self.schedule.subjects["T"]["difficulty"], 2)
        self.assertEqual(len([e for e in events if e.is_work]), 112)
        self.assertEqual(len([e for e in events if e.kind == "exam"]), 8)

    def test_today_starts_after_friday_prayer(self):
        self.assertIsNone(self.schedule.at(at("2026-12-11T13:14:59")))
        first = self.schedule.at(at("2026-12-11T13:15:00"))
        self.assertEqual(first.task_id, "M1")
        self.assertEqual(first.slot, 5)
        self.assertEqual(self.schedule.events[0], first)

    def test_exact_study_break_next_boundary(self):
        self.assertEqual(self.schedule.at(at("2026-12-11T14:04:59")).task_id, "M1")
        self.assertEqual(self.schedule.at(at("2026-12-11T14:05:00")).kind, "break")
        self.assertEqual(self.schedule.at(at("2026-12-11T14:15:00")).task_id, "M2")

    def test_timezone_is_muscat_even_if_system_is_utc(self):
        now = datetime(2026, 12, 11, 9, 15, tzinfo=timezone.utc)
        self.assertEqual(self.schedule.at(now).task_id, "M1")
        with self.assertRaises(ValueError):
            self.schedule.at(datetime(2026, 12, 11, 13, 15))

    def test_saturdays_now_end_at_nine(self):
        self.assertEqual(self.schedule.on(date(2026, 12, 12)), ())
        for day in (19, 26):
            events = self.schedule.on(date(2026, 12, day))
            self.assertEqual(events[0].start.hour, 8)
            self.assertEqual(events[-1].end.hour, 21)
            self.assertIsNone(self.schedule.at(at(f"2026-12-{day}T21:00:00")))

    def test_all_daily_study_and_break_intervals_are_contiguous(self):
        for day in range(11, 28):
            events = [e for e in self.schedule.on(date(2026, 12, day)) if e.kind != "exam"]
            for left, right in zip(events, events[1:]):
                self.assertEqual(left.end, right.start)

    def test_exams_and_study_precede_their_exam(self):
        exams = {e.subject: e for e in self.schedule.events if e.kind == "exam"}
        self.assertEqual(exams["T"].start, at("2026-12-28T10:30:00"))
        self.assertEqual(exams["W"].end, at("2026-12-28T10:00:00"))
        self.assertEqual(exams["A"].end, at("2026-12-24T11:00:00"))
        for event in self.schedule.events:
            if event.kind == "study":
                self.assertLess(event.end, exams[event.subject].start)

    def test_after_last_exam(self):
        now = at("2026-12-28T12:30:00")
        self.assertIsNone(self.schedule.at(now))
        self.assertIsNone(self.schedule.next(now))
        self.assertIsNone(self.schedule.next_exam(now))

    def test_countdown_does_not_finish_a_fraction_early(self):
        self.assertEqual(countdown(.1), "00:01")
        self.assertEqual(countdown(0), "00:00")
        self.assertEqual(countdown(-5), "00:00")
        self.assertEqual(countdown(3661), "01:01:01")


class StateAndTimerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.json"
        self.schedule = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.state = State(self.path, self.schedule)
        self.event = self.schedule.by_id["2026-12-11-M1"]
        self.now = at("2026-12-11T13:15:00")

    def test_completion_is_explicit_and_survives_restart(self):
        alerts = Alerts(self.schedule, self.state)
        alerts.poll(self.now)
        alerts.poll(self.event.end)
        self.assertEqual(self.state.completed, set())
        self.state.mark(self.event.id, True)
        self.assertIn(self.event.id, State(self.path, self.schedule).completed)
        self.state.mark(self.event.id, False)
        self.assertNotIn(self.event.id, State(self.path, self.schedule).completed)

    def test_pause_resume_and_restart_with_remaining_time(self):
        timer = ManualTimer.start(self.event, self.now)
        timer.pause(self.now + timedelta(minutes=10))
        self.assertEqual(timer.remaining(self.now + timedelta(hours=3)), 2400)
        self.state.manual = timer
        self.state.save()
        restored = State(self.path, self.schedule).manual
        self.assertTrue(restored.paused)
        resumed_at = self.now + timedelta(hours=1)
        restored.resume(resumed_at)
        self.assertEqual(restored.remaining(resumed_at + timedelta(minutes=5)), 2100)
        self.assertEqual(restored.remaining(resumed_at + timedelta(hours=1)), 0)

    def test_running_manual_counts_elapsed_offline_time(self):
        self.state.manual = ManualTimer.start(self.event, self.now)
        self.state.save()
        restored = State(self.path, self.schedule).manual
        self.assertEqual(restored.remaining(self.now + timedelta(minutes=15)), 2100)
        self.assertEqual(restored.remaining(self.now + timedelta(days=1)), 0)

    def test_bad_state_is_preserved(self):
        self.path.write_text("{broken", encoding="utf-8")
        recovered = State(self.path, self.schedule)
        self.assertIsNotNone(recovered.warning)
        self.assertTrue(list(self.path.parent.glob("state-damaged-*.json")))
        recovered.save()
        self.assertIsInstance(json.loads(self.path.read_text()), dict)

    def test_invalid_manual_state_is_ignored(self):
        self.assertIsNone(ManualTimer.from_json({"event_id": self.event.id, "deadline": "2026-12-11T13:20:00"}, self.schedule))
        self.assertIsNone(ManualTimer.from_json({"event_id": "missing"}, self.schedule))

    def test_alerts_deduplicate_after_restart(self):
        alerts = Alerts(self.schedule, self.state)
        self.assertEqual(len(alerts.poll(self.now)), 1)
        self.assertEqual(len(alerts.poll(self.now + timedelta(seconds=1))), 0)
        restored = State(self.path, self.schedule)
        self.assertEqual(Alerts(self.schedule, restored).poll(self.now), [])

    def test_warning_exact_five_minutes(self):
        alerts = Alerts(self.schedule, self.state)
        alerts.poll(self.now)
        self.assertEqual(alerts.poll(self.event.end - timedelta(seconds=301)), [])
        warnings = alerts.poll(self.event.end - timedelta(seconds=300))
        self.assertEqual([n.title for n in warnings], ["تبقّت ٥ دقائق"])
        self.assertEqual(alerts.poll(self.event.end - timedelta(seconds=299)), [])

    def test_resume_skips_historical_alerts(self):
        alerts = Alerts(self.schedule, self.state)
        alerts.poll(self.now)
        notices = alerts.poll(at("2026-12-18T10:10:00"))
        self.assertEqual(len(notices), 1)
        self.assertIn(self.schedule.at(at("2026-12-18T10:10:00")).id, notices[0].key)

    def test_disabled_notifications_are_not_replayed(self):
        self.state.data["notifications"] = False
        alerts = Alerts(self.schedule, self.state)
        self.assertEqual(alerts.poll(self.now), [])
        self.state.data["notifications"] = True
        self.assertEqual(Alerts(self.schedule, self.state).poll(self.now), [])

    def test_break_end_and_daily_end_notifications(self):
        alerts = Alerts(self.schedule, self.state)
        notices = alerts.poll(at("2026-12-11T14:10:00"))
        self.assertTrue(any(n.key.endswith(":soon") for n in notices))
        alerts.poll(at("2026-12-11T19:59:59"))
        notices = alerts.poll(at("2026-12-11T20:00:00"))
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0].title, "انتهت جلسات هذا الوقت")


if __name__ == "__main__":
    unittest.main()
