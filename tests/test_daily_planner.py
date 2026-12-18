from copy import deepcopy
from datetime import date,datetime,timedelta
from pathlib import Path
import json,tempfile,unittest
from core import ZONE,Schedule
from prayer_times import prayers,minute
from daily_planner import all_days,day_info,rebuild,update_day,update_settings,validate_prayer_conflicts
from plan_store import PlanStore,PlanError
from test_plan_editor import example

class DailyPlannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.data=example()
        self.base=self.root/'schedule.json';self.base.write_text(json.dumps(self.data))
        self.store=PlanStore(self.base,self.root/'data');self.now=datetime(2027,1,10,7,tzinfo=ZONE)

    def test_prayers_change_with_date_and_are_overridable(self):
        first=prayers(date(2026,12,17));last=prayers(date(2026,12,30))
        self.assertEqual(len(first['items']),5)
        friday=prayers(date(2026,12,18))['items'][1]
        self.assertEqual((datetime.fromisoformat(friday['end'])-datetime.fromisoformat(friday['start'])).total_seconds()/60,60)
        self.assertNotEqual(first['items'],last['items'])
        self.assertTrue(300<=minute(first['items'][0]['time'])<=340)
        self.assertTrue(710<=minute(first['items'][1]['time'])<=740)
        edit=prayers(date(2026,12,17),overrides={'dhuhr':'12:10'})
        self.assertEqual(edit['items'][1]['time'],'12:10')
        with self.assertRaises(ValueError):prayers(date(2026,12,17),overrides={'fajr':'22:00'})

    def test_sections_cover_every_day_and_drop_finished_exams(self):
        rows=all_days(self.data)
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]['priorities'][0]['subject'],'M')
        self.assertEqual(rows[-1]['priorities'],[])
        self.assertEqual(rows[-1]['exams'][0]['id'],'exam')

    def test_rebuild_keeps_exam_and_never_overlaps_or_works_after_test(self):
        before=deepcopy(self.data);draft=rebuild(self.data,self.store,now=self.now)
        self.assertEqual(self.data,before)
        self.assertIn(next(e for e in self.data['events'] if e['id']=='exam'),draft['events'])
        self.assertFalse(self.store.path.exists())
        validate_prayer_conflicts(draft)
        rows=draft['events']
        for a,b in zip(rows,rows[1:]):self.assertLessEqual(a['end'],b['start'])
        studies=[e for e in rows if e['kind']=='study']
        self.assertTrue(studies)
        self.assertTrue(all(e['end']<='2027-01-12T08:00:00+04:00' for e in studies if e['subject']=='M'))
        self.assertTrue(any(e['title']=='تجهيز ووصول للامتحان' for e in rows))
        self.assertTrue(any('تعافٍ' in e['title'] for e in rows))

    def test_completed_and_elapsed_work_keeps_identity(self):
        draft=rebuild(self.data,self.store,now=self.now,completed={'lesson'})
        self.assertIn(self.data['events'][0],draft['events'])
        draft=rebuild(self.data,self.store,now=self.now+timedelta(hours=2))
        self.assertIn(self.data['events'][0],draft['events'])

    def test_rest_day_and_single_day_rebuild(self):
        update_day(self.data,'2027-01-10',dict(rest=True,minutes=0,priorities=[]))
        draft=rebuild(self.data,self.store,now=self.now,only_day='2027-01-10')
        self.assertFalse(any(e['kind']=='study' and e['start'][:10]=='2027-01-10' for e in draft['events']))
        self.assertTrue(any(e['id']=='exam' for e in draft['events']))

    def test_invalid_settings_do_not_mutate_plan(self):
        before=deepcopy(self.data)
        with self.assertRaises(PlanError):update_settings(self.data,dict(start='22:00',end='08:00'))
        self.assertEqual(self.data,before)
        with self.assertRaises(PlanError):update_day(self.data,'2027-01-10',dict(minutes=-10))
        self.assertEqual(self.data,before)

    def test_writing_only_is_short_and_practice_only(self):
        self.data['events'].append(dict(id='english-exam',kind='exam',subject='E',title='Writing',pages='',target='',
          start='2027-01-11T08:00:00+04:00',end='2027-01-11T10:00:00+04:00'))
        draft=rebuild(self.data,self.store,now=self.now)
        rows=[e for e in draft['events'] if e['kind']=='study' and e['subject']=='E']
        self.assertTrue(rows)
        self.assertTrue(all(draft['tailoring']['phases'][e['id']]=='practice' for e in rows))
        self.assertLessEqual(sum((datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['start'])).total_seconds()/60 for e in rows),25)

    def test_factory_supports_every_hard_subject_before_first_exam(self):
        from portable_release import fresh_plan
        root=Path(__file__).resolve().parents[1]
        doc=fresh_plan(root)
        for value in ('2026-12-17','2026-12-18','2026-12-19'):
            work=[e for e in doc['events'] if e['kind']=='study' and e['start'][:10]==value]
            self.assertTrue(set('MCPAW').issubset({e['subject'] for e in work}))
            actual=sum((datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['start'])).total_seconds()/60 for e in work)
            self.assertEqual(actual,day_info(doc,date.fromisoformat(value))['budget'])
        self.assertTrue(any(e['pages'] for e in doc['events'] if e['kind']=='study'))
        validate_prayer_conflicts(doc)

    def test_manual_priority_order_is_saved_and_breaks_same_day_ties(self):
        self.data['events'].append(dict(id='english-exam',kind='exam',subject='E',title='Writing',pages='',target='',
          start='2027-01-12T11:00:00+04:00',end='2027-01-12T12:00:00+04:00'))
        update_day(self.data,'2027-01-10',dict(priorities=['E','M'],note='Keep this note'))
        result=day_info(self.data,date(2027,1,10))
        self.assertEqual([x['subject'] for x in result['priorities']],['E','M'])
        update_day(self.data,'2027-01-10',dict(priorities=['M','E']))
        self.assertEqual(day_info(self.data,date(2027,1,10))['note'],'Keep this note')
        self.store.save(self.data)
        self.assertEqual(self.store.read()['planning']['days']['2027-01-10']['priorities'],['M','E'])

    def test_manual_priority_does_not_override_nearest_exam(self):
        self.data['events'].append(dict(id='english-exam',kind='exam',subject='E',title='Writing',pages='',target='',
          start='2027-01-11T08:00:00+04:00',end='2027-01-11T10:00:00+04:00'))
        update_day(self.data,'2027-01-10',dict(priorities=['M','E']))
        self.assertEqual(day_info(self.data,date(2027,1,10))['priorities'][0]['subject'],'E')

    def test_malformed_manual_priorities_fail_without_mutation(self):
        before=deepcopy(self.data)
        for values in ('M',{'M':1},[[]],['unknown']):
            with self.assertRaises(PlanError):update_day(self.data,'2027-01-10',dict(priorities=values))
            self.assertEqual(self.data,before)

    def test_moved_exam_changes_daily_priority(self):
        self.data['events'].append(dict(id='english-exam',kind='exam',subject='E',title='Writing',pages='',target='',
          start='2027-01-11T08:00:00+04:00',end='2027-01-11T10:00:00+04:00'))
        self.assertEqual(day_info(self.data,date(2027,1,10))['priorities'][0]['subject'],'E')

if __name__=='__main__':unittest.main()
