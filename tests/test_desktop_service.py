"""Desktop contract tests use isolated profiles and never contact an API."""
from pathlib import Path
from datetime import datetime
import json
import tempfile
import unittest
from unittest.mock import patch
from core import ZONE
from desktop_service import DesktopService
from test_plan_editor import example


class DesktopServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.template=example()
        (self.root/'schedule.json').write_text(json.dumps(self.template),encoding='utf-8')
        self.now=datetime(2027,1,10,8,10,tzinfo=ZONE)
        self.service=DesktopService(self.root,self.root/'data',clock=lambda:self.now)

    def test_snapshot_is_json_serializable_and_matches_shared_timer(self):
        data=self.service.snapshot()
        json.dumps(data)
        self.assertEqual(data['timer']['token'],'event:lesson')
        self.assertEqual(data['daily']['tasks'],1)
        self.assertEqual(len(data['exams']),1)
        self.assertEqual(len(data['badges']),24)
        self.assertEqual(self.service.snapshot('2099-01-01')['day'],'2027-01-12')

    def test_completion_persists_and_changes_revision(self):
        before=self.service.snapshot()['revision']
        self.service.dispatch('complete',dict(id='lesson',completed=True))
        self.assertGreater(self.service.snapshot()['revision'],before)
        reloaded=DesktopService(self.root,self.root/'data',clock=lambda:self.now)
        self.assertEqual(reloaded.snapshot()['daily']['done'],1)

    def test_stale_timer_action_is_rejected(self):
        with self.assertRaises(ValueError):
            self.service.dispatch('timer_action',dict(action='complete',token='event:exam'))
        self.assertFalse(self.service.state.completed)

    def test_timer_completion_and_manual_pause_share_backend(self):
        self.service.dispatch('timer_action',dict(action='complete',token='event:lesson'))
        self.assertIn('lesson',self.service.state.completed)
        self.service.dispatch('manual_start',dict(id='lesson'))
        token=self.service.snapshot()['timer']['token']
        self.service.dispatch('timer_action',dict(action='pause',token=token))
        self.assertTrue(self.service.state.manual.paused)

    def test_edit_is_draft_until_save_and_keeps_completion(self):
        self.service.dispatch('complete',dict(id='lesson',completed=True))
        self.service.dispatch('draft_settings',dict(title='My timetable'))
        self.assertEqual(self.service.snapshot()['title'],self.template['title'])
        self.service.dispatch('draft_save')
        self.assertEqual(self.service.snapshot()['title'],'My timetable')
        self.assertEqual(self.service.snapshot()['daily']['done'],1)
        self.assertEqual(json.loads((self.root/'schedule.json').read_text())['title'],self.template['title'])

    def test_discard_clears_ai_candidate_and_keeps_saved_plan(self):
        self.service.dispatch('draft_settings',dict(title='Saved timetable'))
        self.service.dispatch('draft_save')
        saved_bytes=self.service.store.path.read_bytes()
        self.service.dispatch('draft_settings',dict(title='Unsaved change'))
        self.service.candidate=self.service.draft_data()
        result=self.service.dispatch('draft_reset')
        self.assertEqual(result['title'],'Saved timetable')
        self.assertFalse(self.service.snapshot()['draft_dirty'])
        self.assertIsNone(self.service.candidate)
        self.assertTrue(self.service.cancel_ai.is_set())
        self.assertEqual(self.service.store.path.read_bytes(),saved_bytes)
        with self.assertRaises(ValueError):self.service.dispatch('ai_accept')

    def test_weak_note_is_preserved_when_toggling_confidence(self):
        self.service.dispatch('review',dict(id='lesson',confidence='difficult',note='read textbook'))
        self.service.dispatch('review',dict(id='lesson',confidence='secure'))
        self.assertEqual(self.service.state.review_for('lesson')['note'],'read textbook')

    def test_failed_ai_leaves_schedule_and_draft_unchanged(self):
        before=self.service.draft_data()
        with patch('desktop_service.generate',side_effect=ValueError('offline')):
            with self.assertRaises(ValueError):self.service.ai_generate(dict(key='test-key'))
        self.assertEqual(self.service.draft_data(),before)
        self.assertFalse(self.service.ai_busy)
        self.assertFalse(self.service.store.path.exists())
        self.assertFalse((self.root/'data/state.json').exists())

    def test_report_escapes_subject_and_title(self):
        self.service.schedule.data['title']='<script>bad</script>'
        self.assertIn('&lt;script&gt;',self.service.report_html())
        self.assertNotIn('<script>',self.service.report_html())

    def test_daily_edits_and_rebuild_are_draft_until_saved(self):
        self.service.dispatch('planning_day',dict(day='2027-01-10',values=dict(start='10:00',end='18:00',minutes=90,priorities=['M'])))
        self.assertEqual(self.service.dispatch('planning_get')['days'][0]['budget'],90)
        self.service.dispatch('auto_plan',dict(day='2027-01-10'))
        self.assertFalse(self.service.store.path.exists())
        self.service.dispatch('draft_save')
        self.assertEqual(self.service.snapshot()['day_info']['budget'],90)
        self.assertTrue(self.service.snapshot()['day_info']['priorities'][0]['manual'])

    def test_rebuild_preserves_active_manual_timer_without_granting_credit(self):
        self.service.dispatch('manual_start',dict(id='lesson'))
        self.service.dispatch('auto_plan',dict(day='2027-01-10'))
        self.assertTrue(any(e['id']=='lesson' for e in self.service.draft_data()['events']))
        self.assertNotIn('lesson',self.service.state.completed)
        self.assertEqual(self.service.state.manual.event_id,'lesson')

    def test_pdf_library_stays_in_profile(self):
        source=self.root/'paper.pdf';source.write_bytes(b'%PDF-1.4\n test')
        row=self.service.import_pdf(source,dict(subject='M',title='Practice'))
        self.assertTrue(self.service.library.path_for(row['id']).is_relative_to(self.root/'data'))
        self.assertFalse(Path(row['filename']).is_absolute())
        self.assertEqual(self.service.dispatch('resources')['records'][0]['title'],'Practice')
        path=self.service.library.path_for(row['id'])
        self.service.dispatch('resource_remove',dict(id=row['id']))
        self.assertFalse(path.exists())
        self.assertFalse(self.service.dispatch('resources')['records'])

if __name__=='__main__':unittest.main()
