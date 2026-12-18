"""Persistent paper imports, offline opening, and real practice-session routing."""
from datetime import datetime
from pathlib import Path
import json
import tempfile
import unittest
from urllib.parse import urlparse, parse_qs

from core import Schedule, State, ZONE
from exam_resources import ARCHIVE_URL, ARCHIVE_YEAR, ARCHIVE_TERM, ResourceLibrary, practice_task

ROOT=Path(__file__).resolve().parents[1]


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.schedule=Schedule(ROOT/'schedule.json')
        self.state=State(self.root/'state.json',self.schedule)
        self.library=ResourceLibrary(self.root/'papers',{'M','C','P','A','W','E','I','T'})
        self.source=self.root/'نموذج تدريب.pdf'
        self.source.write_bytes((ROOT/'assets/study-plan.pdf').read_bytes())

    def add(self,**options):
        return self.library.import_pdf(self.source,**dict(subject='M',**options))

    def test_archive_preserves_every_supplied_filter(self):
        parsed=urlparse(ARCHIVE_URL)
        self.assertEqual(parsed.scheme,'https')
        self.assertEqual(parsed.hostname,'home.moe.gov.om')
        query=parse_qs(parsed.query,keep_blank_values=True)
        self.assertEqual(query,dict(GetLang=['en'],m=['zawity'],CatID=['2'],g=['2'],
                                    y=[ARCHIVE_YEAR],t=[ARCHIVE_TERM],s=[''],q=['']))

    def test_imported_copy_opens_after_original_is_removed_and_app_restarts(self):
        record=self.add(title='اختبار الرياضيات')
        self.source.unlink()
        restored=ResourceLibrary(self.root/'papers',{'M'})
        self.assertEqual(restored.records()[0]['title'],'اختبار الرياضيات')
        self.assertTrue(restored.path_for(record['id']).read_bytes().startswith(b'%PDF-'))
        self.assertEqual(restored.records()[0]['origin'],'local_import')

    def test_duplicate_imports_deduplicate_and_answer_keys_remain_distinct(self):
        first=self.add()
        self.assertEqual(self.add()['id'],first['id'])
        answer=self.add(kind='answers')
        self.assertNotEqual(first['id'],answer['id'])
        self.assertEqual(len(self.library.records()),2)
        self.assertEqual(self.library.path_for(first['id']),self.library.path_for(answer['id']))

    def test_file_practice_status_is_persistent_and_separate_from_curriculum(self):
        record=self.add()
        self.library.mark_practiced(record['id'],True)
        self.assertTrue(self.library.records()[0]['practiced'])
        self.assertFalse(self.state.completed)
        self.library.mark_practiced(record['id'],False)
        self.assertFalse(self.library.records()[0]['practiced'])

    def test_remove_deletes_the_pdf_and_keeps_shared_copy_until_last_entry(self):
        paper=self.add()
        answer=self.add(kind='answers')
        path=self.library.path_for(paper['id'])
        self.library.remove(paper['id'])
        self.assertEqual([row['id'] for row in self.library.records()],[answer['id']])
        self.assertTrue(path.is_file())
        self.library.remove(answer['id'])
        self.assertFalse(self.library.records())
        self.assertFalse(path.exists())
        with self.assertRaises(ValueError):self.library.remove(paper['id'])

    def test_remove_tolerates_a_pdf_already_missing_from_disk(self):
        record=self.add()
        self.library.path_for(record['id']).unlink()
        self.library.remove(record['id'])
        self.assertFalse(self.library.records())

    def test_rejects_saved_html_and_cleans_partial_import(self):
        self.source.write_text('<html>Access denied</html>')
        with self.assertRaises(ValueError):self.add()
        self.assertFalse(self.library.records())
        self.assertFalse(list((self.root/'papers/files').iterdir()))

    def test_invalid_subject_or_year_does_not_write_library(self):
        with self.assertRaises(ValueError):self.library.import_pdf(self.source,subject='unknown')
        with self.assertRaises(ValueError):self.add(year='2026')
        self.assertFalse(self.library.index.exists())

    def test_corrupt_metadata_is_backed_up_and_paths_cannot_escape_library(self):
        record=self.add()
        data=self.library.records()
        data[0]['filename']='../../outside.pdf'
        self.library.index.write_text(json.dumps(data))
        self.assertFalse(self.library.records())
        with self.assertRaises(ValueError):self.library.path_for(record['id'])
        self.library.index.write_text('{broken')
        self.assertFalse(self.library.records())
        self.assertTrue(list(self.library.root.glob('library-damaged-*.json')))

    def test_missing_pdf_reports_an_error(self):
        record=self.add()
        self.library.path_for(record['id']).unlink()
        with self.assertRaises(FileNotFoundError):self.library.path_for(record['id'])

    def test_english_resource_practice_uses_existing_twenty_minute_writing_task(self):
        now=datetime(2026,12,17,18,tzinfo=ZONE)
        for code in ('E','T'):
            event=practice_task(self.schedule,self.state,code,now)
            self.assertEqual(event.title,'كتابة قصيرة وتصحيح')
            self.assertEqual(event.minutes,20)
        self.assertFalse(self.state.completed)

    def test_current_practice_is_preferred_and_completed_tasks_are_skipped(self):
        task=next(e for e in self.schedule.events
                  if self.schedule.data['tailoring']['phases'].get(e.id)=='practice' and e.subject=='M')
        self.assertEqual(practice_task(self.schedule,self.state,'M',task.start),task)
        self.state.mark(task.id,True,task.start)
        self.assertNotEqual(practice_task(self.schedule,self.state,'M',task.start),task)

    def test_practice_is_not_scheduled_after_subject_exam_starts(self):
        exam=next(e for e in self.schedule.events if e.kind=='exam' and e.subject=='M')
        self.assertIsNone(practice_task(self.schedule,self.state,'M',exam.start))
