"""Curriculum editing, reviewed AI import, scheduling and cache invalidation."""
from copy import deepcopy
from datetime import datetime,date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch
from core import ZONE
from desktop_service import DesktopService
from gemini_planner import generate_subjects,GeminiError
from plan_store import PlanError,PlanStore,save_subject,remove_subject,restore_subject,curriculum_proposals,merge_curriculum
from subject_units import normalize_units,CurriculumError,unit_focus
from daily_planner import rebuild
from test_plan_editor import example
from test_gemini_planner import response,KEY


def proposed(name='علوم'):
    return dict(name=name,priority='high',hardness_rank=2,scope='من فهرس الطالب',study_mode='full',
                units=[dict(title='الخلايا',topics=['التركيب','النقل'],pages='ص 12–24')])


class SubjectUnitsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.template=example()
        (self.root/'schedule.json').write_text(json.dumps(self.template),encoding='utf-8')
        self.service=DesktopService(self.root,self.root/'data',clock=lambda:datetime(2027,1,10,7,tzinfo=ZONE))
        self.store=self.service.store

    def test_existing_profiles_get_archived_biology_without_writing_or_scheduling_it(self):
        draft=self.service.draft_data()
        self.assertEqual(draft['subjects']['BIO']['name'],'الأحياء')
        self.assertTrue(draft['subjects']['BIO']['archived'])
        self.assertFalse(any(e['subject']=='BIO' for e in draft['events']))
        self.assertFalse(self.store.path.exists())
        self.assertNotIn('BIO',json.loads((self.root/'schedule.json').read_text())['subjects'])

    def test_units_round_trip_and_ordinary_edit_preserves_unit_ids(self):
        code=self.service.dispatch('subject_save',dict(code=None,name='علوم',units=proposed()['units']))
        first=self.service.draft_data()['subjects'][code]['units']
        self.service.dispatch('draft_save')
        self.service.dispatch('subject_save',dict(code=code,name='العلوم'))
        self.assertEqual(self.service.draft_data()['subjects'][code]['units'],first)
        self.service.dispatch('draft_save')
        reloaded=DesktopService(self.root,self.root/'data')
        self.assertEqual(reloaded.draft_data()['subjects'][code]['units'],first)
        self.assertEqual(first[0]['topics'],['التركيب','النقل'])

    def test_difficulty_requires_an_integer_rank(self):
        for value in (True,2.0,'2',-1,6):
            data=self.service.draft_data();before=deepcopy(data)
            with self.assertRaises(PlanError):save_subject(data,'M',name='رياضيات',rank=value)
            self.assertEqual(data,before)

    def test_invalid_units_are_rejected_without_partial_subject_mutation(self):
        base=self.service.draft_data()
        bad=[None,'unit',[dict(title='')],[dict(title='x',topics='not a list')],
             [dict(title='x'),dict(title='x')],[dict(title='x',topics=['a','A'])],
             [dict(title='x',pages=9)],[dict(title='x')]*61,
             [dict(id='same',title='a'),dict(id='same',title='b')]]
        for units in bad:
            if units is None:continue
            candidate=deepcopy(base)
            with self.assertRaises(PlanError):save_subject(candidate,'M',name='رياضيات',units=units)
            self.assertEqual(candidate,base)

    def test_editing_biology_stays_archived_and_restore_is_explicit(self):
        self.service.dispatch('subject_save',dict(code='BIO',name='الأحياء',units=proposed()['units']))
        self.assertTrue(self.service.draft_data()['subjects']['BIO']['archived'])
        self.service.dispatch('subject_restore',dict(code='BIO'))
        self.assertFalse(self.service.draft_data()['subjects']['BIO']['archived'])
        self.assertFalse(any(x['subject']=='BIO' for x in self.service.draft_data()['events']))

    def test_restore_rejects_duplicate_active_name(self):
        draft=self.service.draft_data();draft['subjects']['old']={**draft['subjects']['M'],'archived':True}
        with self.assertRaises(PlanError):restore_subject(draft,'old')
        self.assertTrue(draft['subjects']['old']['archived'])

    def test_unit_ids_survive_matching_ai_titles(self):
        old=normalize_units(proposed()['units'])
        updated=normalize_units(proposed()['units'],old)
        self.assertEqual(updated[0]['id'],old[0]['id'])

    def test_proposal_is_reviewable_and_selected_merge_preserves_events(self):
        base=self.service.draft_data();before=deepcopy(base)
        rows=curriculum_proposals(base,dict(subjects=[proposed(),proposed('الأحياء')]))
        self.assertTrue(rows[1]['existing']);self.assertTrue(rows[1]['archived'])
        draft=merge_curriculum(base,rows,[1],[])
        self.assertTrue(draft['subjects']['BIO']['archived'])
        self.assertEqual(draft['subjects']['BIO']['units'][0]['title'],'الخلايا')
        self.assertEqual(draft['events'],base['events']);self.assertEqual(base,before)
        self.assertFalse(any(s['name']=='علوم' for s in draft['subjects'].values()))

    def test_invalid_or_duplicate_ai_subjects_do_not_partially_apply(self):
        base=self.service.draft_data();before=deepcopy(base)
        for result in ({'subjects':[]},{'subjects':[proposed(),proposed()]},
                       {'subjects':[proposed(),{**proposed('أخرى'),'units':'bad'}]},
                       {'subjects':[{**proposed(),'hardness_rank':True}]}):
            with self.assertRaises(PlanError):curriculum_proposals(base,result)
            self.assertEqual(base,before)

    def test_ai_request_sends_header_key_and_curriculum_text_only(self):
        data=self.service.draft_data();data['activity']='PRIVATE_ACTIVITY';data['reviews']='PRIVATE_NOTES'
        requests=[]
        def opener(request,timeout):requests.append(request);return BytesIO(response(dict(summary='راجع الكتاب',subjects=[proposed()])))
        result=generate_subjects(data,api_key=KEY,instructions='علوم: الخلايا، التركيب، النقل، ص 12–24',opener=opener)
        self.assertEqual(result['subjects'][0]['name'],'علوم')
        request=requests[0];body=request.data.decode()
        self.assertEqual(request.get_header('X-goog-api-key'),KEY)
        self.assertNotIn(KEY,body);self.assertNotIn('PRIVATE_',body)
        self.assertNotIn('event',json.loads(body)['contents'][0]['parts'][0]['text'])
        self.assertIn('responseJsonSchema',json.loads(body)['generationConfig'])

    def test_empty_or_invalid_ai_output_is_not_accepted(self):
        for raw in (dict(summary='أضف فهرسًا',subjects=[]),dict(subjects='bad')):
            with self.assertRaises(GeminiError):
                generate_subjects(self.service.draft_data(),api_key=KEY,instructions='فهرس',opener=lambda *a,**k:BytesIO(response(raw)))

    def test_service_ai_import_is_draft_until_saved_and_discardable(self):
        with patch('desktop_service.generate_subjects',return_value=dict(summary='اقتراح',subjects=[proposed()])):
            preview=self.service.dispatch('curriculum_generate',dict(key=KEY,instructions='فهرس العلوم'))
        self.assertFalse(self.service.dirty);self.assertFalse(self.store.path.exists())
        self.service.dispatch('curriculum_accept',dict(selected=[0],activate=[0]))
        code=preview['subjects'][0]['code']
        self.assertIn(code,self.service.draft_data()['subjects'])
        self.assertNotIn(code,self.service.schedule.subjects)
        self.service.dispatch('draft_reset')
        self.assertNotIn(code,self.service.draft_data()['subjects'])
        with self.assertRaises(PlanError):self.service.dispatch('curriculum_accept',dict(selected=[0]))

    def test_stale_ai_import_keeps_newer_manual_edits(self):
        with patch('desktop_service.generate_subjects',return_value=dict(subjects=[proposed()])):
            self.service.dispatch('curriculum_generate',dict(key=KEY,instructions='فهرس'))
        self.service.dispatch('subject_save',dict(code='M',name='رياضيات معدّلة'))
        with self.assertRaises(PlanError):self.service.dispatch('curriculum_accept',dict(selected=[0],activate=[0]))
        self.assertEqual(self.service.draft_data()['subjects']['M']['name'],'رياضيات معدّلة')

    def test_failed_and_cancelled_generation_leave_no_import_candidate(self):
        before=self.service.draft_data()
        with patch('desktop_service.generate_subjects',side_effect=GeminiError('offline')):
            with self.assertRaises(GeminiError):self.service.dispatch('curriculum_generate',dict(key=KEY,instructions='فهرس'))
        self.assertFalse(self.service.ai_busy);self.assertIsNone(self.service.curriculum_candidate)
        def cancel(*a,**k):self.service.cancel_ai.set();return dict(subjects=[proposed()])
        with patch('desktop_service.generate_subjects',side_effect=cancel):
            with self.assertRaises(GeminiError):self.service.dispatch('curriculum_generate',dict(key=KEY,instructions='فهرس'))
        self.assertEqual(self.service.draft_data(),before)
        self.assertFalse(self.service.dirty);self.assertIsNone(self.service.curriculum_candidate)

    def test_planning_cache_reuses_reads_but_invalidates_after_edits(self):
        import desktop_service
        with patch('desktop_service.all_days',wraps=desktop_service.all_days) as calls:
            first=self.service.dispatch('planning_get');first['days'].clear()
            self.assertTrue(self.service.dispatch('planning_get')['days'])
            self.assertEqual(calls.call_count,1)
            self.service.dispatch('subject_save',dict(code='M',name='رياضيات معدّلة'))
            self.service.dispatch('planning_get');self.assertEqual(calls.call_count,2)
            self.service.dispatch('draft_reset');self.service.dispatch('planning_get')
            self.assertEqual(calls.call_count,3)

    def test_units_feed_generated_sessions_and_only_supplied_pages(self):
        data=self.service.draft_data();data['subjects']['M']['units']=normalize_units(proposed()['units'])
        draft=rebuild(data,self.store,now=self.service.clock())
        work=[x for x in draft['events'] if x['kind']=='study' and x['subject']=='M' and not x.get('review_only')]
        self.assertTrue(work)
        self.assertTrue(all('الخلايا' in x['title'] and 'التركيب' in x['target'] and x['pages']=='ص 12–24' for x in work))
        data['subjects']['M']['units'][0]['pages']=''
        again=rebuild(data,self.store,now=self.service.clock())
        self.assertTrue(all(not x['pages'] for x in again['events'] if x['kind']=='study' and x['subject']=='M' and not x.get('review_only')))

    def test_ai_updates_add_units_and_preserve_existing_priority_and_topics(self):
        base=self.service.draft_data()
        base['subjects']['M']['units']=normalize_units([dict(title='الخلايا',topics=['درس قديم'],pages='ص 5')])
        rows=curriculum_proposals(base,dict(subjects=[{**proposed('رياضيات'),'priority':'standard','hardness_rank':0}]))
        self.assertEqual(rows[0]['priority'],'high')
        self.assertEqual(rows[0]['hardness_rank'],1)
        self.assertEqual(rows[0]['units'][0]['topics'],['درس قديم','التركيب','النقل'])
        self.assertEqual(rows[0]['units'][0]['id'],base['subjects']['M']['units'][0]['id'])

    def test_timer_snapshots_send_unit_count_instead_of_full_syllabus(self):
        self.service.dispatch('subject_save',dict(code='M',name='رياضيات',units=proposed()['units']))
        self.service.dispatch('draft_save')
        subject=next(x for x in self.service.snapshot()['subjects'] if x['code']=='M')
        self.assertEqual(subject['unit_count'],1)
        self.assertNotIn('units',subject)
        self.assertEqual(self.service.draft_data()['subjects']['M']['units'][0]['title'],'الخلايا')

    def test_units_are_in_timetable_ai_context(self):
        from gemini_planner import generation_context
        data=self.service.draft_data();data['subjects']['M']['units']=normalize_units(proposed()['units'])
        self.assertEqual(generation_context(data,'خطة مراجعة')['subjects']['M']['units'][0]['title'],'الخلايا')


if __name__=='__main__':unittest.main()
