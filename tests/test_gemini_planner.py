"""Gemini requests, key handling and validation using controlled HTTP responses."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError,URLError
import json
import tempfile
import unittest
from unittest.mock import patch

from gemini_planner import generate,generation_context,draft_from_response,GeminiError,NoRedirect
from plan_store import PlanStore,PlanError
from test_plan_editor import example
from api_secrets import attributes,remember_key

KEY='test-not-a-real-api-key'


def result(**changes):
    row=dict(date='2027-01-10',start='10:00',end='10:30',kind='study',subject='M',title='تطبيق مولّد',pages='',target='حل سؤالين',phase='practice')
    row.update(changes)
    return dict(summary='مسودة للمراجعة',events=[row])


def response(payload,finish='STOP'):
    return json.dumps({'candidates':[{'finishReason':finish,'content':{'parts':[{'text':json.dumps(payload,ensure_ascii=False)}]}}]}).encode()


class GeminiPlannerTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name);self.base=self.root/'base.json'
        self.data=example();self.base.write_text(json.dumps(self.data))
        self.store=PlanStore(self.base,self.root/'data')

    def call(self,payload=None,**changes):
        return generate(self.data,api_key=KEY,instructions='متاح من العاشرة إلى الثانية عشرة',
                        opener=lambda request,timeout:BytesIO(response(payload or result())),**changes)

    def test_key_is_only_in_header_and_personal_state_is_not_in_payload(self):
        requests=[]
        self.data['reviews']={'private':'DO_NOT_SEND_REVIEW'}
        self.data['activity']={'private':'DO_NOT_SEND_ACTIVITY'}
        def opener(request,timeout):requests.append(request);return BytesIO(response(result()))
        generate(self.data,api_key=KEY,instructions='متاح صباحًا',opener=opener)
        request=requests[0]
        self.assertEqual(request.get_method(),'POST')
        self.assertEqual(request.get_header('X-goog-api-key'),KEY)
        self.assertNotIn(KEY,request.full_url)
        self.assertNotIn(KEY,request.data.decode())
        self.assertNotIn('DO_NOT_SEND',request.data.decode())
        payload=json.loads(request.data)
        self.assertEqual(payload['generationConfig']['responseMimeType'],'application/json')
        self.assertIn('responseJsonSchema',payload['generationConfig'])

    def test_generation_returns_draft_without_saving_or_modifying_current_plan(self):
        before=deepcopy(self.data)
        generated=self.call()
        draft=draft_from_response(self.data,generated,self.store)
        self.assertEqual(self.data,before)
        self.assertFalse(self.store.path.exists())
        self.assertTrue(any(e['title']=='تطبيق مولّد' for e in draft['events']))
        self.assertTrue(any(e['id']=='exam' for e in draft['events']))
        self.assertIn('lesson',draft['retired_work_ids'])

    def test_fixed_exam_and_break_are_kept_exactly(self):
        draft=draft_from_response(self.data,result(),self.store)
        for identifier in ('exam','break'):
            self.assertEqual(next(e for e in draft['events'] if e['id']==identifier),next(e for e in self.data['events'] if e['id']==identifier))

    def test_breaks_can_be_regenerated_but_exams_cannot(self):
        draft=draft_from_response(self.data,result(start='09:00',end='09:30'),self.store,keep_breaks=False)
        self.assertFalse(any(e['id']=='break' for e in draft['events']))
        self.assertTrue(any(e['id']=='exam' for e in draft['events']))

    def test_overlapping_or_after_exam_generated_sessions_are_rejected(self):
        for change in ({'start':'09:00','end':'09:30'},{'date':'2027-01-12','start':'11:00','end':'11:30'}):
            with self.assertRaises(PlanError):draft_from_response(self.data,result(**change),self.store)
        self.assertFalse(self.store.path.exists())

    def test_unknown_subject_exam_injection_and_non_writing_english_are_rejected(self):
        for change in ({'subject':'unknown'},{'kind':'exam'},{'subject':'E','phase':'book'}):
            with self.assertRaises(PlanError):draft_from_response(self.data,result(**change),self.store)

    def test_missing_key_and_model_url_are_rejected_before_network(self):
        for key,model in (('', 'gemini-3.5-flash-lite'),(KEY,'https://elsewhere/model')):
            with self.assertRaises(GeminiError):
                generate(self.data,api_key=key,instructions='وقت متاح',model=model,
                         opener=lambda *a,**k:self.fail('Network must not be called'))

    def test_http_errors_are_useful_and_do_not_echo_keys(self):
        for status in (401,403,404,429,503):
            def opener(*a,**k):raise HTTPError('https://api.invalid',status,KEY,None,None)
            with self.assertRaises(GeminiError) as caught:
                generate(self.data,api_key=KEY,instructions='وقت متاح',opener=opener)
            self.assertNotIn(KEY,str(caught.exception))

    def test_offline_request_does_not_write_a_plan(self):
        def offline(*a,**k):raise URLError('unavailable')
        with self.assertRaises(GeminiError):generate(self.data,api_key=KEY,instructions='وقت متاح',opener=offline)
        self.assertFalse(self.store.path.exists())

    def test_incomplete_and_non_json_outputs_are_rejected(self):
        for content in (response(result(),finish='MAX_TOKENS'),b'not json',b'{"candidates":[]}'):
            with self.assertRaises(GeminiError):
                generate(self.data,api_key=KEY,instructions='وقت متاح',opener=lambda *a,**k:BytesIO(content))

    def test_empty_generation_has_no_effect(self):
        with self.assertRaises(GeminiError):self.call({'summary':'لا يوجد وقت متاح','events':[]})
        self.assertFalse(self.store.path.exists())

    def test_context_is_minimal_and_horizon_is_bounded(self):
        context=generation_context(self.data,'وقت متاح')
        self.assertNotIn('events',context)
        self.assertGreater(len(context['fixed_events']),2)
        self.assertEqual(len(context['days']),3)
        self.assertTrue(any('صلاة' in x['title'] for x in context['fixed_events']))
        self.data['end_date']='2027-06-01'
        with self.assertRaises(GeminiError):generation_context(self.data,'وقت متاح')

    def test_keyring_unavailable_does_not_fall_back_to_plaintext(self):
        with patch('api_secrets.secret_api',return_value=None),patch('api_secrets.native_keyring',return_value=None):
            with self.assertRaises(ValueError):remember_key(self.root,KEY)
        self.assertFalse(any(KEY.encode() in p.read_bytes() for p in self.root.rglob('*') if p.is_file()))
        self.assertNotIn(str(self.root),json.dumps(attributes(self.root)))

    def test_prayer_overlap_and_excess_daily_budget_are_rejected(self):
        from daily_planner import day_info
        from datetime import date,datetime,timedelta
        info=day_info(self.data,date(2027,1,10))
        at=datetime.fromisoformat(info['prayers']['items'][1]['start'])
        with self.assertRaises(PlanError):
            draft_from_response(self.data,result(start=at.strftime('%H:%M'),end=(at+timedelta(minutes=15)).strftime('%H:%M')),self.store)
        self.data['planning']={'daily_minutes':30}
        with self.assertRaises(PlanError):
            draft_from_response(self.data,result(start='10:00',end='11:00'),self.store)

    def test_api_keys_are_not_forwarded_through_redirects(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,'Found',{},'https://other.invalid'))


if __name__=='__main__':unittest.main()
