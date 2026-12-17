"""Persistence and history invariants for editable and AI-generated plans."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import json
import tempfile
import unittest

from core import Schedule,State,ZONE,ManualTimer
from plan_store import PlanStore,PlanError,save_subject,remove_subject,save_event,archive_event,blank_plan
from progress import Progress
from study_plan import WeakReviewPlanner


def example():
    return dict(schema_version=1,id='editable-test',title='خطة تجريبية',timezone='Asia/Muscat',
                start_date='2027-01-10',end_date='2027-01-12',subjects={
                    'M':dict(name='رياضيات',difficulty=4,scope='',priority='high',hardness_rank=1),
                    'E':dict(name='إنجليزي',difficulty=1,scope='',priority='standard',study_mode='writing_only'),
                    'R':dict(name='احتياط',difficulty=None,scope='')},
                events=[dict(id='lesson',kind='study',subject='M',title='تطبيق',pages='ص ١٠',target='حل سؤالين',
                             start='2027-01-10T08:00:00+04:00',end='2027-01-10T08:30:00+04:00'),
                        dict(id='break',kind='break',subject=None,title='استراحة',pages='',target='',
                             start='2027-01-10T09:00:00+04:00',end='2027-01-10T09:15:00+04:00'),
                        dict(id='exam',kind='exam',subject='M',title='امتحان',pages='',target='',
                             start='2027-01-12T08:00:00+04:00',end='2027-01-12T10:00:00+04:00')],
                tailoring=dict(phases={'lesson':'practice'}))


class EditablePlanTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name);self.base=self.root/'default.json'
        self.data=example();self.base.write_text(json.dumps(self.data))
        self.store=PlanStore(self.base,self.root/'data')

    def add(self,**changes):
        values=dict(kind='study',subject='M',day='2027-01-10',start='10:00',end='10:30',title='مراجعة')
        values.update(changes)
        return save_event(self.data,**values)

    def test_subject_can_be_added_renamed_and_ranked(self):
        code=save_subject(self.data,None,name='فيزياء',priority='high',rank=2,scope='الوحدة الأولى')
        save_subject(self.data,code,name='الفيزياء',priority='standard',rank=3)
        saved=self.store.save(self.data)
        self.assertEqual(saved.subjects[code]['name'],'الفيزياء')
        self.assertEqual(saved.subjects[code]['hardness_rank'],3)
        self.assertEqual(saved.subjects[code]['priority'],'standard')
        self.assertEqual(self.store.current_path(),self.store.path)

    def test_default_template_is_untouched_and_backup_is_created(self):
        original=self.base.read_bytes()
        self.data['title']='خطة صديقي'
        self.store.save(self.data)
        self.assertEqual(self.base.read_bytes(),original)
        self.assertEqual(self.store.read()['title'],'خطة صديقي')
        self.assertTrue(list((self.root/'data/plan-backups').glob('*.json')))

    def test_times_can_be_changed_without_losing_completion_notes_or_manual_timer(self):
        old=Schedule(self.base);state=State(self.root/'state.json',old)
        at=datetime(2027,1,10,8,tzinfo=ZONE)
        state.mark('lesson',True,at);state.set_review('lesson','secure','ملاحظة')
        state.manual=ManualTimer.start(old.by_id['lesson'],at);state.save()
        save_event(self.data,'lesson',kind='study',subject='M',day='2027-01-11',start='10:00',end='10:30',title='تطبيق محدّث')
        new=self.store.save(self.data)
        restored=State(state.path,new)
        self.assertIn('lesson',restored.completed)
        self.assertEqual(restored.activity,state.activity)
        self.assertEqual(restored.reviews,state.reviews)
        self.assertEqual(restored.manual.event_id,'lesson')
        self.assertEqual(new.by_id['lesson'].start.day,11)

    def test_deleted_completed_session_remains_in_dated_history(self):
        state=State(self.root/'state.json',Schedule(self.base))
        at=datetime(2027,1,10,10,tzinfo=ZONE)
        state.mark('lesson',True,at)
        archive_event(self.data,'lesson');new=self.store.save(self.data)
        restored=State(state.path,new)
        self.assertIn('lesson',restored.completed)
        self.assertEqual(Progress(new,restored).records(at)[0]['event'].id,'lesson')
        self.assertEqual(Progress(new,restored).total()['total'],0)

    def test_removing_subject_archives_events_and_preserves_name_for_history(self):
        remove_subject(self.data,'M');new=self.store.save(self.data)
        self.assertTrue(new.subjects['M']['archived'])
        self.assertFalse(new.events and any(e.subject=='M' for e in new.events))
        self.assertIn('lesson',new.by_id);self.assertIn('exam',new.by_id)

    def test_changing_subject_creates_new_identity_and_archives_original(self):
        new=save_event(self.data,'lesson',kind='study',subject='E',day='2027-01-10',start='08:00',end='08:20',title='كتابة')
        self.assertNotEqual(new,'lesson')
        self.assertIn('lesson',self.data['retired_work_ids'])
        self.store.save(self.data)

    def test_conflicting_edit_is_rejected_without_partial_mutation(self):
        before=deepcopy(self.data)
        with self.assertRaises(PlanError):
            save_event(self.data,'lesson',kind='study',subject='E',day='2027-01-10',start='09:00',end='09:30',title='كتابة')
        self.assertEqual(self.data,before)

    def test_rejects_overlap_invalid_date_and_reversed_time(self):
        for changes in ({'start':'08:15','end':'08:45'},{'day':'bad'}, {'start':'11:00','end':'10:00'}):
            with self.assertRaises(PlanError):self.add(**changes)

    def test_study_after_exam_or_outside_plan_is_rejected(self):
        self.add(day='2027-01-12',start='11:00',end='11:30')
        with self.assertRaises(PlanError):self.store.save(self.data)
        self.assertFalse(self.store.path.exists())
        self.data=example();self.add(day='2027-02-01')
        with self.assertRaises(PlanError):self.store.save(self.data)

    def test_duplicate_exam_and_duplicate_active_name_are_rejected(self):
        with self.assertRaises(PlanError):self.add(kind='exam',day='2027-01-11')
        with self.assertRaises(PlanError):save_subject(self.data,None,name='رياضيات')

    def test_blank_plan_is_valid_and_keeps_old_ids_in_archive(self):
        blank_plan(self.data);new=self.store.save(self.data)
        self.assertFalse(new.events)
        self.assertIn('lesson',new.by_id)
        self.assertFalse(Progress(new,State(self.root/'empty.json',new)).subjects())

    def test_new_custom_reserve_slot_supports_automatic_weak_review(self):
        slot=self.add(kind='reserve',subject='R',start='10:00',end='10:30')
        new=self.store.save(self.data);state=State(self.root/'state.json',new)
        state.set_review('lesson','difficult','خطأ')
        WeakReviewPlanner(new,state).refresh(datetime(2027,1,10,8,tzinfo=ZONE))
        self.assertEqual(state.data['weak_assignments'][slot],'lesson')
        self.assertEqual(new.by_id[slot].minutes,30)

    def test_completed_weak_slot_history_survives_deletion(self):
        slot=self.add(kind='reserve',subject='R',start='10:00',end='10:30')
        live=self.store.save(self.data);state=State(self.root/'state.json',live)
        now=datetime(2027,1,10,8,tzinfo=ZONE)
        state.set_review('lesson','difficult','')
        WeakReviewPlanner(live,state).refresh(now)
        state.mark(slot,True,live.by_id[slot].end)
        archive_event(self.data,slot)
        new=self.store.save(self.data,live)
        restored=State(state.path,new)
        self.assertEqual(new.by_id[slot].kind,'study')
        self.assertTrue(any(r['event'].id==slot for r in Progress(new,restored).records(datetime(2027,1,11,tzinfo=ZONE))))

    def test_invalid_plan_range_is_rejected(self):
        self.data['end_date']='2026-01-01'
        with self.assertRaises(PlanError):self.store.save(self.data)


if __name__=='__main__':unittest.main()
