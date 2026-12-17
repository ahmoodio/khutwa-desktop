"""User-facing search, completion filters, and appearance persistence."""
import json
from pathlib import Path
import tempfile
import unittest

from agenda_filter import matches, normalize
from core import Schedule, State


class AgendaFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schedule = Schedule(Path(__file__).resolve().parents[1] / "schedule.json")
        cls.work = next(e for e in cls.schedule.events
                        if e.is_work and e.id not in cls.schedule.retired_work_ids)
        cls.pause = next(e for e in cls.schedule.events if e.kind == "break")

    def test_arabic_search_ignores_vowels_tatweel_and_alef_forms(self):
        self.assertEqual(normalize("إِسْـلَامِيَّة"), normalize("اسلامية"))
        self.assertEqual(normalize("على"), normalize("علي"))
        self.assertEqual(normalize("ص ٩٩–١٠٣"), normalize("ص 99–103"))

    def test_search_matches_subject_and_topic_and_requires_every_word(self):
        subject = self.schedule.name(self.work)
        query = subject + " " + self.work.title
        self.assertTrue(matches(self.work, self.schedule, set(), query=query))
        self.assertFalse(matches(self.work, self.schedule, set(), query=query + " xyzmissing"))

    def test_filters_combine_and_completion_changes_results(self):
        args = dict(subject=self.work.subject, status="pending")
        self.assertTrue(matches(self.work, self.schedule, set(), **args))
        self.assertFalse(matches(self.work, self.schedule, {self.work.id}, **args))
        self.assertTrue(matches(self.work, self.schedule, {self.work.id}, status="done"))
        self.assertFalse(matches(self.work, self.schedule, set(), subject="missing"))

    def test_breaks_do_not_appear_as_unfinished_work(self):
        self.assertTrue(matches(self.pause, self.schedule, set()))
        self.assertFalse(matches(self.pause, self.schedule, set(), hide_breaks=True))
        self.assertFalse(matches(self.pause, self.schedule, set(), status="pending"))
        self.assertFalse(matches(self.pause, self.schedule, set(), status="done"))

    def test_retired_tasks_are_not_offered_as_pending(self):
        retired = next(iter(self.schedule.retired_work_ids))
        self.assertFalse(matches(self.schedule.by_id[retired], self.schedule, set(), status="pending"))

    def test_theme_survives_restart_without_changing_progress(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            state = State(path, self.schedule)
            state.mark(self.work.id, True, self.work.end)
            state.set_review(self.work.id, "difficult", "ملاحظة محفوظة")
            state.data["theme"] = "dark"
            state.save()
            restored = State(path, self.schedule)
            self.assertEqual(restored.data["theme"], "dark")
            self.assertEqual(restored.completed, state.completed)
            self.assertEqual(restored.reviews, state.reviews)
            self.assertEqual(restored.activity, state.activity)

    def test_old_or_invalid_theme_uses_system_default(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            for theme in (None, "invalid", []):
                path.write_text(json.dumps({"schedule_id": self.schedule.id, "theme": theme}))
                self.assertEqual(State(path, self.schedule).data["theme"], "system")
