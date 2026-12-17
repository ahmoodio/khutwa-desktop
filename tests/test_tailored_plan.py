"""The student's Dec 17 specification and weak-topic recovery behavior."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, date, timedelta
from pathlib import Path
import tempfile
import unittest

from core import Schedule, State, ZONE
from progress import Progress
from study_plan import WeakReviewPlanner, exam_countdown

ROOT = Path(__file__).resolve().parents[1]


def at(day, hour=8, minute=0):
    return datetime(2026,12,day,hour,minute,tzinfo=ZONE)


class TailoredPlanTests(unittest.TestCase):
    def setUp(self):
        self.schedule = Schedule(ROOT/'schedule.json')
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)/'state.json'
        self.state = State(self.path,self.schedule)
        self.planner = WeakReviewPlanner(self.schedule,self.state)

    def tasks(self, day=None):
        return [e for e in self.schedule.events if e.kind=='study' and not e.review_only
                and (day is None or e.start.day==day)]

    def topic(self, code):
        return next(e for e in self.tasks() if e.subject==code)

    def flag(self, code):
        event = self.topic(code)
        self.state.set_review(event.id,'difficult','ارجع إلى مثال الكتاب')
        return event

    def test_difficulty_order_and_priority_are_exact(self):
        self.assertEqual({s:self.schedule.subjects[s]['hardness_rank'] for s in ('W','A','P','M','C')},
                         {'W':1,'A':2,'P':3,'M':4,'C':5})
        for code in ('W','A','P','M','C'):
            self.assertEqual(self.schedule.subjects[code]['priority'],'high')
        for code in ('E','I','T'):
            self.assertEqual(self.schedule.subjects[code]['priority'],'standard')
            self.assertIsNone(self.schedule.subjects[code]['hardness_rank'])

    def test_all_eight_exams_match_the_supplied_timetable(self):
        expected = {'M':(20,8,0,10,30),'E':(21,8,0,10,30),'C':(22,8,0,10,30),
                    'I':(23,8,0,10,0),'A':(24,8,0,11,0),'P':(27,8,0,10,30),
                    'W':(28,8,0,10,0),'T':(30,11,0,13,30)}
        exams = {e.subject:e for e in self.schedule.events if e.kind=='exam'}
        self.assertEqual(set(exams),set(expected))
        for code,(day,h,m,eh,em) in expected.items():
            self.assertEqual(exams[code].start,at(day,h,m))
            self.assertEqual(exams[code].end,at(day,eh,em))
        self.assertEqual(self.schedule.subjects['T']['name'],'مهارات اللغة الإنجليزية')

    def test_english_is_two_short_writing_sessions_per_subject(self):
        for code,days in (('E',[19,20]),('T',[27,29])):
            work=[e for e in self.tasks() if e.subject==code]
            self.assertEqual([e.start.day for e in work],days)
            self.assertEqual([e.minutes for e in work],[20,20])
            self.assertTrue(all(e.title=='كتابة قصيرة وتصحيح' for e in work))
            self.assertEqual(self.schedule.subjects[code]['study_mode'],'writing_only')
        self.assertFalse(self.tasks(28))

    def test_changed_english_tasks_are_archived_without_reusing_completion_ids(self):
        old=Schedule(ROOT/'plan-history/schedule-before-writing-only.json')
        previous=next(e for e in old.events if e.kind=='study' and e.subject=='E' and not e.review_only)
        old_state=State(self.path,old)
        old_state.mark(previous.id,True,at(19,16))
        old_state.set_review(previous.id,'secure','ملاحظة محفوظة')
        restored=State(self.path,self.schedule)
        self.assertIn(previous.id,restored.completed)
        self.assertIn(previous.id,self.schedule.retired_work_ids)
        self.assertEqual(restored.reviews,old_state.reviews)
        self.assertTrue(all(e.id not in restored.completed for e in self.tasks() if e.subject=='E'))

    def test_flagged_english_writing_does_not_schedule_textbook_rereading(self):
        self.flag('E');self.planner.refresh(at(17))
        assigned=next(iter(self.state.data['weak_assignments']))
        self.assertTrue(self.schedule.by_id[assigned].title.startswith('تثبيت الكتابة'))
        self.assertNotIn('أعد قراءة',self.schedule.by_id[assigned].target)

    def test_every_day_has_the_requested_subjects_and_three_learning_stages(self):
        expected = {17:set('MCPWA'),18:set('MCPWA'),19:set('MCPEA'),20:set('ECPWA'),
                    21:set('CPWA'),22:set('IPAW'),23:set('APW'),24:set('PW'),25:set('PW'),
                    26:set('PW'),27:set('WT'),28:set(),29:{'T'}}
        phases = self.schedule.data['tailoring']['phases']
        for day,subjects in expected.items():
            self.assertEqual({e.subject for e in self.tasks(day)},subjects,day)
            for code in subjects:
                expected_phases = {'practice'} if code in ('E','T') else {'book','practice','recall'}
                self.assertEqual({phases[e.id] for e in self.tasks(day) if e.subject==code},
                                 expected_phases,(day,code))
        self.assertFalse(self.tasks(30))

    def test_soonest_exam_has_heavy_review_and_weekends_are_shorter(self):
        for day,code in ((17,'M'),(18,'M'),(19,'M'),(21,'C'),(23,'A'),(24,'P'),(27,'W')):
            totals = defaultdict(int)
            for e in self.tasks(day): totals[e.subject] += e.minutes
            self.assertEqual(totals[code],max(totals.values()),day)
        full = min(sum(e.minutes for e in self.tasks(d)) for d in (17,18,19))
        for day in (25,26):
            self.assertLess(sum(e.minutes for e in self.tasks(day)),full)
            self.assertGreaterEqual(min(e.start.hour for e in self.tasks(day)),9)
        self.assertTrue(any('موقوت' in e.title for e in self.tasks(26) if e.subject=='P'))

    def test_no_late_work_and_no_study_after_its_exam(self):
        for event in self.schedule.events:
            if event.kind!='study': continue
            self.assertLessEqual(event.end,at(event.start.day,21))
            self.assertLessEqual(event.end,self.planner.exams[event.subject].start)
        self.assertEqual(self.schedule.start_date,date(2026,12,17))
        self.assertEqual(self.schedule.end_date,date(2026,12,30))

    def test_prayer_windows_and_post_exam_recovery_are_free_of_study(self):
        for event in self.schedule.events:
            if event.kind!='study': continue
            d=event.start.day
            windows=[(at(d,12),at(d,13,15)),(at(d,15),at(d,15,30)),
                     (at(d,17,20),at(d,17,50)),(at(d,18,35),at(d,19,5))]
            if d in (18,25): windows[0]=(at(d,11),at(d,13,15))
            for left,right in windows:
                self.assertFalse(event.start<right and event.end>left,event.id)
            exam=next((e for e in self.planner.exams.values() if e.start.day==d),None)
            if exam and d!=30:
                self.assertFalse(exam.end <= event.start < at(d,13,15),event.id)

    def test_each_exam_has_light_review_and_travel_buffer(self):
        for exam in self.planner.exams.values():
            morning=next(e for e in self.schedule.on(exam.start.date()) if e.id.endswith('-morning'))
            buffer=next(e for e in self.schedule.on(exam.start.date()) if e.id.endswith('-exam-buffer'))
            self.assertEqual(morning.subject,exam.subject)
            self.assertEqual(morning.minutes,5 if exam.subject in ('E','T') else 20)
            self.assertEqual(buffer.end,exam.start-timedelta(minutes=45))
            self.assertEqual(morning.end,buffer.start)

    def test_legacy_history_survives_without_granting_new_credit(self):
        old=Schedule(ROOT/'plan-history/schedule-before-tailoring.json')
        legacy=next(e for e in old.events if e.kind=='study' and e.subject=='T')
        old_state=State(self.path,old)
        old_state.mark(legacy.id,True,at(16,16))
        old_state.set_review(legacy.id,'difficult','ملاحظة قديمة')
        old_state.data['theme']='dark';old_state.save()
        restored=State(self.path,self.schedule)
        self.assertIn(legacy.id,restored.completed)
        self.assertEqual(restored.reviews,old_state.reviews)
        self.assertEqual(restored.activity,old_state.activity)
        self.assertEqual(restored.data['theme'],'dark')
        self.assertEqual(self.schedule.by_id[legacy.id].subject,'LEGACY_IT')
        self.assertEqual(Progress(self.schedule,restored).total()['done'],0)
        self.assertEqual(Progress(self.schedule,restored).subjects()['T']['done'],0)

    def test_weak_topics_get_distinct_slots_before_their_exams(self):
        math=self.flag('M');arabic=self.flag('A')
        self.assertTrue(self.planner.refresh(at(17)))
        assignments=self.state.data['weak_assignments']
        self.assertEqual(len(assignments),2)
        first=min(assignments,key=lambda key:self.schedule.by_id[key].start)
        self.assertEqual(assignments[first],math.id)
        for slot,source in assignments.items():
            e=self.schedule.by_id[slot]
            self.assertEqual(e.subject,self.schedule.by_id[source].subject)
            self.assertTrue(e.review_only)
            self.assertLessEqual(e.end,self.planner.exams[e.subject].start)
        self.assertFalse(self.planner.refresh(at(17)))
        self.assertFalse(self.state.completed)

    def test_harder_subject_breaks_equal_exam_deadline_ties(self):
        arabic=self.flag('A');sst=self.flag('W')
        self.planner.exams['W']=replace(self.planner.exams['W'],start=self.planner.exams['A'].start)
        self.planner.refresh(at(17))
        first=next(iter(self.state.data['weak_assignments']))
        self.assertEqual(self.state.data['weak_assignments'][first],sst.id)

    def test_completing_re_read_resolves_weakness_without_fake_source_completion(self):
        source=self.flag('M');self.planner.refresh(at(17))
        slot=next(iter(self.state.data['weak_assignments']))
        self.state.mark(slot,True,self.schedule.by_id[slot].end)
        self.assertEqual(self.state.reviews[source.id]['confidence'],'secure')
        self.assertNotIn(source.id,self.state.completed)
        self.assertEqual(self.state.reviews[source.id]['note'],'ارجع إلى مثال الكتاب')
        self.assertEqual(Progress(self.schedule,self.state).total()['done'],0)

    def test_missed_re_read_is_rescheduled_and_survives_restart(self):
        source=self.flag('M');self.planner.refresh(at(17))
        first=next(iter(self.state.data['weak_assignments']))
        now=self.schedule.by_id[first].end+timedelta(minutes=1)
        self.planner.refresh(now)
        future=[slot for slot,src in self.state.data['weak_assignments'].items()
                if src==source.id and self.schedule.by_id[slot].start>=now]
        self.assertEqual(len(future),1)
        other_schedule=Schedule(ROOT/'schedule.json')
        other_state=State(self.path,other_schedule)
        WeakReviewPlanner(other_schedule,other_state).refresh(now)
        self.assertEqual(other_state.data['weak_assignments'],self.state.data['weak_assignments'])
        self.assertEqual(other_schedule.by_id[future[0]],self.schedule.by_id[future[0]])

    def test_undo_re_read_reopens_request_and_followup_rating_targets_source(self):
        source=self.flag('M');self.planner.refresh(at(17))
        slot=next(iter(self.state.data['weak_assignments']))
        self.state.mark(slot,True,self.schedule.by_id[slot].end)
        self.state.mark(slot,False,self.schedule.by_id[slot].end)
        self.assertEqual(self.state.reviews[source.id]['confidence'],'difficult')
        self.state.set_review(slot,'secure','فهمت المثال')
        self.assertEqual(self.state.reviews[source.id],{'confidence':'secure','note':'فهمت المثال'})
        self.assertEqual(self.state.review_for(slot),self.state.reviews[source.id])

    def test_completed_manual_review_resolves_weakness_once(self):
        from core import ManualTimer
        source=self.flag('M')
        self.state.mark(source.id,True,at(17))
        self.state.set_review(source.id,'difficult','ملاحظة')
        self.state.manual=ManualTimer.start(source,at(17))
        self.assertTrue(self.state.record_manual_review(at(17,9)))
        self.assertEqual(self.state.reviews[source.id]['confidence'],'secure')
        self.assertFalse(self.state.record_manual_review(at(17,9)))

    def test_unflagging_releases_future_slot(self):
        source=self.flag('M');self.planner.refresh(at(17))
        slot=next(iter(self.state.data['weak_assignments']))
        self.state.set_review(source.id,'secure','ملاحظة')
        self.planner.refresh(at(17))
        self.assertFalse(self.state.data['weak_assignments'])
        self.assertEqual(self.schedule.by_id[slot].kind,'reserve')

    def test_full_capacity_waits_without_moving_other_lessons_or_exams(self):
        weak=[e for e in self.tasks() if e.subject=='M']
        for e in weak: self.state.set_review(e.id,'difficult','')
        static=[e for e in self.schedule.events if e.id not in self.planner.slots]
        self.planner.refresh(at(19,20,59))
        self.assertTrue(self.planner.waiting)
        self.assertEqual(static,[e for e in self.schedule.events if e.id not in self.planner.slots])
        for slot,source in self.state.data['weak_assignments'].items():
            self.assertLessEqual(self.schedule.by_id[slot].end,self.planner.exams['M'].start)

    def test_malformed_assignments_are_discarded(self):
        self.state.data['weak_assignments']={'missing':'missing',next(iter(self.planner.slots)):[]}
        self.planner.refresh(at(17))
        self.assertEqual(self.state.data['weak_assignments'],{})

    def test_countdown_handles_start_end_and_sub_minute_boundaries(self):
        exam=self.planner.exams['T']
        self.assertIn('1 د',exam_countdown(exam,exam.start-timedelta(seconds=1)))
        self.assertEqual(exam_countdown(exam,exam.start),'الامتحان جارٍ')
        self.assertEqual(exam_countdown(exam,exam.end),'انتهى الامتحان')
