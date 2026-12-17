"""Density-aware scheduling, partial curriculum credit, and lossless upgrade."""
from datetime import date, datetime, timedelta
from pathlib import Path
import copy
import json
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Alerts, ManualTimer, Schedule, State, ZONE
from progress import Progress

COMPLETIONS = {
    "2026-12-11-C1": "2026-12-11T15:40:00+04:00",
    "2026-12-11-I1": "2026-12-11T18:25:00+04:00",
    "2026-12-11-I2": "2026-12-11T20:00:00+04:00",
    "2026-12-11-M1": "2026-12-11T14:00:00+04:00",
    "2026-12-11-M2": "2026-12-11T14:50:00+04:00",
    "2026-12-11-M_a": "2026-12-11T17:00:00+04:00",
    "2026-12-12-C2": "2026-12-13T20:58:00+04:00",
    "2026-12-12-M3": "2026-12-13T16:50:00+04:00",
    "2026-12-12-M4": "2026-12-14T09:53:00+04:00",
    "2026-12-13-R_early": "2026-12-13T17:56:00+04:00",
    "2026-12-13-XM1": "2026-12-13T18:20:00+04:00",
}

class DensityPlanTests(unittest.TestCase):
    def setUp(self):
        self.old = Schedule(ROOT / "plan-history/schedule-before-dec14.json")
        self.new = Schedule(ROOT / "plan-history/schedule-before-completion-audit.json")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.json"
        self.now = datetime(2026, 12, 14, 10, 30, tzinfo=ZONE)

    def seed(self, schedule=None):
        state = State(self.path, schedule or self.old)
        for key, instant in COMPLETIONS.items():
            state.mark(key, True, datetime.fromisoformat(instant))
        state.set_review("2026-12-11-I2", "review", "تثبيت صفات الحروف")
        return state

    def test_all_original_events_and_completed_content_remain_addressable(self):
        self.assertEqual(self.old.id, self.new.id)
        for old in self.old.events:
            self.assertEqual(old, self.new.by_id[old.id])
        for key in COMPLETIONS:
            self.assertNotIn(key, self.new.retired_work_ids)
        self.assertEqual(len(self.new.progress_catalog), 86)
        self.assertEqual(sum(row["weight"] for row in self.new.progress_catalog), 3705)

    def test_complete_state_round_trip_preserves_notes_manual_timer_and_every_field(self):
        state = self.seed()
        archived = next(e for e in self.new.archived_events if e.kind == "study")
        state.set_review(archived.id, "difficult", "ملاحظة قديمة محفوظة حتى بعد تقسيم المهمة")
        state.manual = ManualTimer.start(archived, self.now)
        state.manual.pause(self.now + timedelta(minutes=7))
        state.data.update(sound=False, floating_enabled=True, floating_above=False)
        state.announced.update((archived.id + ":start", "older-break:soon"))
        state.save()
        before = json.loads(self.path.read_text())
        restored = State(self.path, self.new)
        restored.save()
        self.assertEqual(json.loads(self.path.read_text()), before)

    def test_existing_progress_streak_and_every_earned_badge_are_unchanged(self):
        state = self.seed()
        a, b = Progress(self.old, state), Progress(self.new, State(self.path, self.new))
        self.assertEqual(a.total(), b.total())
        self.assertEqual(a.subjects(), b.subjects())
        self.assertEqual(a.streak(self.now), b.streak(self.now))
        self.assertEqual(a.earned_badges(self.now), b.earned_badges(self.now))
        self.assertEqual(b.total()["done"], 9)
        self.assertEqual(b.streak(self.now)["current"], 2)
        for day in (11, 12, 13):
            self.assertEqual(a.day(date(2026, 12, day), self.now), b.day(date(2026, 12, day), self.now))

    def test_partial_completion_credits_only_its_share_and_undo_is_exact(self):
        state = self.seed(self.new)
        progress = Progress(self.new, state)
        baseline = progress.total()
        part = self.new.by_id["density-v3-M5a"]
        state.mark(part.id, True, part.end)
        self.assertAlmostEqual(progress.total()["done_minutes"] - baseline["done_minutes"], 50 * 50 / 140)
        self.assertEqual(progress.total()["done"], baseline["done"])
        state.mark(part.id, True, part.end)
        state.mark(part.id, False, part.end)
        self.assertEqual(progress.total(), baseline)
        for code in ("M5a", "M5b", "M5c"):
            event = self.new.by_id["density-v3-" + code]
            state.mark(event.id, True, event.end)
        row = next(row for row in progress.credit_rows() if row[0].task_id == "M5")
        self.assertEqual(row[2], 1)
        total = progress.total()
        state.mark(row[0].id, True, self.now)
        self.assertEqual(progress.total(), total)

    def test_review_and_manual_repetition_do_not_duplicate_curriculum_credit(self):
        state = self.seed(self.new)
        progress = Progress(self.new, state)
        baseline = progress.total()
        event = self.new.by_id["density-v3-I2review"]
        self.assertTrue(event.review_only)
        state.mark(event.id, True, event.end)
        self.assertEqual(progress.total(), baseline)
        state.manual = ManualTimer.start(event, event.end)
        state.record_manual_review(event.end)
        self.assertEqual(progress.total(), baseline)

    def test_split_task_starts_subject_and_eventually_all_curriculum_can_be_finished(self):
        state = self.seed(self.new)
        part = self.new.by_id["density-v3-P1a"]
        state.mark(part.id, True, part.end)
        progress = Progress(self.new, state)
        badge = next(item for item in progress.badge_states(part.end) if item["badge"].metric == "started_subjects")
        self.assertEqual(badge["value"], 4)
        for event in self.new.events:
            if event.is_work and event.id.startswith("density-v3-"):
                state.mark(event.id, True, event.end)
        self.assertEqual(progress.total()["done"], 86)
        self.assertEqual(progress.total()["fraction"], 1)

    def test_retired_backlog_is_not_recommended_but_saved_weakness_survives(self):
        state = self.seed(self.new)
        pending = Progress(self.new, state).revisit(self.now)
        self.assertTrue(any(e.id == "2026-12-11-I2" for e, _ in pending))
        self.assertFalse(any(e.id in self.new.retired_work_ids for e, _ in pending))

    def test_obsolete_slots_do_not_run_before_the_new_start(self):
        retired = next(e for e in self.new.events if e.id in self.new.retired_work_ids)
        self.assertIsNone(self.new.at(retired.start))
        upcoming = self.new.next(retired.start, work_only=True)
        self.assertNotIn(upcoming.id, self.new.retired_work_ids)

    def test_dense_splits_preserve_every_original_page(self):
        def pages(value):
            normalized = value.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789')).replace('–', '-')
            return {page for a, b in re.findall(r'(\d+)\s*-\s*(\d+)', normalized)
                    for page in range(int(a), int(b)+1)}
        primary = {'M5','M6','M8','M9','M10','C4','C5','C6','C9','P1','P2','P3','P4','P6','P8',
                   'I3','I4','I5','I6','A1','A2','A3','A4','A56','A7','E1','E2','E3','E4','E6','T1','T2','W3'}
        for row in self.new.progress_catalog:
            original = self.new.by_id[row['event_id']]
            if original.task_id not in primary: continue
            covered = set().union(*(pages(self.new.by_id[item['event_id']].pages) for item in row['components']))
            self.assertTrue(pages(original.pages) <= covered, (original.task_id, pages(original.pages)-covered))

    def test_time_capacity_prayer_and_exam_boundaries(self):
        work = [e for e in self.new.events if e.id.startswith("density-v3-") and e.is_work]
        self.assertEqual(len(work), 111)
        self.assertEqual(work[0].start, datetime(2026, 12, 14, 11, tzinfo=ZONE))
        exams = {e.subject: e for e in self.new.events if e.kind == "exam"}
        self.assertEqual(list(exams.values()), [e for e in self.old.events if e.kind == "exam"])
        for event in work:
            self.assertLessEqual(event.minutes, 50)
            self.assertLessEqual(event.end.hour, 21)
            if event.kind == "study":
                self.assertLess(event.end, exams[event.subject].start)
        for day in range(14, 28):
            tasks = [e for e in work if e.start.day == day]
            self.assertLessEqual(sum(e.minutes for e in tasks), 465)
            for hour, minute, duration in ((12, 0, 30), (15, 0, 30), (17, 20, 30), (18, 35, 30)):
                start = datetime(2026, 12, day, hour, minute, tzinfo=ZONE)
                end = start + timedelta(minutes=duration)
                self.assertFalse(any(e.start < end and e.end > start for e in tasks), (day, hour))
        self.assertEqual(sum(e.minutes for e in work if e.subject == "T"), 480)
        self.assertEqual(sum(e.minutes for e in work), 5060)
        self.assertEqual(len([e for e in work if e.start.day == 16]), 10)

    def test_new_notification_is_not_suppressed_by_old_task_history(self):
        state = self.seed(self.new)
        old = next(e for e in self.old.events if e.task_id == "P1")
        state.announced.add(Alerts.key(old, "start"))
        part = self.new.by_id["density-v3-P1a"]
        notices = Alerts(self.new, state).poll(part.start)
        self.assertEqual([n.key for n in notices], [Alerts.key(part, "start")])
        self.assertEqual(Alerts(self.new, State(self.path, self.new)).poll(part.start), [])

    def test_bad_mapping_cannot_overcredit_or_cross_subjects(self):
        for mutation in ("share", "subject"):
            raw = copy.deepcopy(self.new.data)
            row = next(item for item in raw["progress_catalog"] if len(item["components"]) > 1)
            if mutation == "share":
                row["components"][0]["share"] = 1
            else:
                target = next(e for e in self.new.events if e.kind == "study" and e.subject != self.new.by_id[row["event_id"]].subject)
                row["components"][0]["event_id"] = target.id
            path = Path(self.tmp.name) / (mutation + ".json")
            path.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                Schedule(path)

if __name__ == "__main__":
    unittest.main()
