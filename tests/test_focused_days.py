"""Two-subject days preserve content, time budgets, existing credit and exam deadlines."""
from collections import Counter,defaultdict
from dataclasses import replace
from datetime import date,datetime,timedelta
from pathlib import Path
import json,re,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import Schedule,State,ManualTimer,Alerts,ZONE
from progress import Progress
from test_density_plan import COMPLETIONS

def printed_pages(text):
    value=text.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789')).replace('–','-')
    result=set()
    for match in re.finditer(r'ص\s*(\d+)(?:\s*-\s*(\d+))?',value):
        book=re.findall(r'المؤنس|المفيد|الصفي|المهارات',value[:match.start()])
        result.update((book[-1] if book else '',n) for n in range(int(match[1]),int(match[2] or match[1])+1))
    return result

class FocusedDayTests(unittest.TestCase):
    def setUp(self):
        self.old=Schedule(ROOT/'plan-history/schedule-before-focused-days.json')
        # Regression suite for the preserved v2.5 plan, superseded by tailoring.
        self.new=Schedule(ROOT/'plan-history/schedule-before-tailoring.json')
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'state.json';self.now=datetime(2026,12,14,19,17,tzinfo=ZONE)
        self.state=State(self.path,self.old)
        for key,at in COMPLETIONS.items():self.state.mark(key,True,datetime.fromisoformat(at))
        for key in ('density-v3-P1a','density-v3-M5a'):self.state.mark(key,True,self.old.by_id[key].end)
        self.state.set_review('2026-12-11-I2','review','ملاحظة محفوظة')

    def tasks(self,schedule,day=None):
        return [e for e in schedule.events if e.kind=='study' and e.id not in schedule.retired_work_ids and (day is None or e.start.date()==day)]

    def test_every_remaining_study_day_has_two_or_three_subjects(self):
        for day in range(14,28):
            tasks=self.tasks(self.new,date(2026,12,day))
            subjects={e.subject for e in tasks}
            self.assertGreaterEqual(len(subjects),2,(day,subjects));self.assertLessEqual(len(subjects),3,(day,subjects))
            if day>=15:
                groups=[e.subject for i,e in enumerate(tasks) if i==0 or tasks[i-1].subject!=e.subject]
                self.assertEqual(len(groups),len(set(groups)),(day,groups))
        self.assertFalse(self.tasks(self.new,date(2026,12,28)))

    def test_each_subject_keeps_its_full_remaining_time_budget(self):
        def totals(schedule):
            result=Counter()
            for e in schedule.events:
                if e.is_work and e.id not in schedule.retired_work_ids and e.id not in self.state.completed:result[e.subject]+=e.minutes
            return result
        self.assertEqual(totals(self.old),totals(self.new))
        self.assertEqual(totals(self.new)['T'],480)
        self.assertEqual(sum(totals(self.new).values()),4840)

    def test_every_old_portion_is_fully_allocated_without_overlap_or_missing_pages(self):
        intervals=defaultdict(list);pages=defaultdict(set)
        for key,parts in self.new.data['source_allocations'].items():
            event=self.new.by_id[key]
            self.assertEqual(sum(p['minutes'] for p in parts),event.minutes)
            for part in parts:
                old=self.old.by_id[part['event_id']]
                self.assertEqual(old.subject,event.subject)
                self.assertEqual(part['minutes'],part['to_minute']-part['from_minute'])
                intervals[old.id].append((part['from_minute'],part['to_minute']))
                pages[old.id]|=printed_pages(part['pages'])
        expected={e.id for e in self.tasks(self.old) if e.id not in self.state.completed and e.id!='density-v3-C3'}
        self.assertEqual(set(intervals),expected)
        for key,spans in intervals.items():
            cursor=0
            for a,b in sorted(spans):self.assertEqual(a,cursor,key);cursor=b
            self.assertEqual(cursor,self.old.by_id[key].minutes,key)
            self.assertTrue(printed_pages(self.old.by_id[key].pages)<=pages[key],key)

    def test_completed_events_and_the_live_chemistry_session_are_unchanged(self):
        for key in self.state.completed|{'density-v3-C3'}:self.assertEqual(self.old.by_id[key],self.new.by_id[key])
        self.assertEqual(self.new.at(self.now).id,'density-v3-C3')
        self.assertEqual(self.new.next(self.now,work_only=True).subject,'P')
        self.assertEqual(self.new.next(self.now,work_only=True).start.hour,20)
        self.assertEqual(self.new.next(self.now,work_only=True).start.minute,10)

    def test_personal_roundtrip_and_all_current_progress_are_identical(self):
        archived=next(e for e in self.old.events if e.id not in self.state.completed and e.id in {a.id for a in self.new.archived_events} and e.kind=='study')
        self.state.set_review(archived.id,'difficult','ملاحظة للمهمة القديمة محفوظة')
        self.state.manual=ManualTimer.start(archived,self.now);self.state.manual.pause(self.now+timedelta(minutes=3))
        self.state.data.update(floating_enabled=True,sound=False);self.state.save()
        raw=json.loads(self.path.read_text());restored=State(self.path,self.new);restored.save()
        self.assertEqual(raw,json.loads(self.path.read_text()))
        a,b=Progress(self.old,self.state),Progress(self.new,restored)
        self.assertEqual(a.total(),b.total())
        old_subjects, new_subjects = a.subjects(), b.subjects()
        # The user's subject rename changes the label, while credit stays fixed.
        self.assertEqual(new_subjects['T']['name'], 'مهارات اللغة الإنجليزية')
        old_subjects['T']['name'] = new_subjects['T']['name']
        self.assertEqual(old_subjects, new_subjects)
        self.assertEqual(a.streak(self.now),b.streak(self.now));self.assertEqual(a.earned_badges(self.now),b.earned_badges(self.now))

    def test_new_partial_credit_undo_and_full_completion_do_not_double_count(self):
        state=State(self.path,self.new);progress=Progress(self.new,state);baseline=progress.total()
        event=next(e for e in self.tasks(self.new,date(2026,12,15)) if e.subject=='M')
        state.mark(event.id,True,event.end)
        self.assertGreater(progress.total()['fraction'],baseline['fraction'])
        self.assertEqual(progress.total()['done'],baseline['done'])
        state.mark(event.id,False,event.end);self.assertEqual(progress.total(),baseline)
        for e in self.tasks(self.new):
            if e.id not in state.completed:state.mark(e.id,True,e.end)
        self.assertEqual(progress.total()['done'],86);self.assertEqual(progress.total()['fraction'],1)
        restored=Progress(self.new,State(self.path,self.new));self.assertEqual(restored.total(),progress.total())

    def test_all_subjects_complete_before_their_own_exam_and_remain_complete_after(self):
        state=State(self.path,self.new);progress=Progress(self.new,state);first_full=None
        for event in self.new.events:
            if event.kind=='study' and event.id not in self.new.retired_work_ids and event.id not in state.completed:
                self.assertGreater(event.end,self.now)
                state.mark(event.id,True,event.end)
                if progress.total()['fraction']==1 and first_full is None:first_full=event.end
            if event.kind=='exam':self.assertEqual(progress.subjects()[event.subject]['fraction'],1,event.subject)
        self.assertEqual(first_full,datetime(2026,12,27,20,5,tzinfo=ZONE))
        progress.badge_states(datetime(2026,12,28,12,31,tzinfo=ZONE))
        self.assertEqual(progress.total()['fraction'],1)
        self.assertTrue(all(s['fraction']==1 for s in progress.subjects().values()))

    def test_full_timed_practice_and_writing_are_not_fragmented(self):
        for code in ('Mmock','Cmock','E6b','A9'):
            source='density-v3-'+code
            pieces=[p for parts in self.new.data['source_allocations'].values() for p in parts if p['event_id']==source]
            self.assertEqual(len(pieces),1,code)
            self.assertEqual(pieces[0]['minutes'],self.old.by_id[source].minutes)
        mock=self.new.by_id['density-v3-Mmock']
        for key,parts in self.new.data['source_allocations'].items():
            if any(p['event_id']=='density-v3-Mcorrect' for p in parts):self.assertGreaterEqual(self.new.by_id[key].start,mock.end)

    def test_exam_prayer_and_night_boundaries_are_preserved(self):
        old_exams = [replace(e, title='امتحان مهارات اللغة الإنجليزية',
                             start=e.start + timedelta(days=2, minutes=30), end=e.end + timedelta(days=2, hours=1),
                             target='وفق جدول وزارة التعليم المرفق: الأربعاء ٣٠ ديسمبر، ١١:٠٠–١٣:٣٠؛ زمن الإجابة ساعتان ونصف. جهّز أدواتك واحضر مبكرًا.') if e.subject == 'T' else e
                     for e in self.old.events if e.kind == 'exam']
        self.assertEqual(old_exams, [e for e in self.new.events if e.kind=='exam'])
        elective_exam = next(e for e in self.new.events if e.kind == 'exam' and e.subject == 'T')
        self.assertEqual(elective_exam.start.date(), date(2026, 12, 30))
        self.assertEqual(elective_exam.start.weekday(), 2)
        self.assertEqual(self.new.end_date, elective_exam.end.date())
        self.assertEqual(self.new.data['completion_deadlines']['T']['exam_start'], elective_exam.start.isoformat())
        for day in range(14,28):
            tasks=self.tasks(self.new,date(2026,12,day))
            for e in tasks:self.assertLessEqual(e.end,datetime(2026,12,day,21,tzinfo=ZONE))
            for h,m,length in ((12,0,30),(15,0,30),(17,20,30),(18,35,30)):
                a=datetime(2026,12,day,h,m,tzinfo=ZONE);b=a+timedelta(minutes=length)
                self.assertFalse(any(e.start<b and e.end>a for e in tasks))
            if day in (18,25):self.assertFalse(any(e.start.hour==11 for e in tasks))
        self.assertEqual(sum(e.minutes for e in self.tasks(self.new,date(2026,12,16))),465)

    def test_moved_task_notifies_at_new_time_without_losing_old_alert_history(self):
        state=State(self.path,self.new);old=self.old.by_id['density-v3-P1b'];new=self.new.by_id[old.id]
        state.announced.add(Alerts.key(old,'start'));state.save()
        self.assertIn(Alerts.key(new,'start'),[n.key for n in Alerts(self.new,state).poll(new.start)])
        self.assertIn(Alerts.key(old,'start'),state.announced)
        self.assertEqual(Alerts(self.new,State(self.path,self.new)).poll(new.start),[])

if __name__=='__main__':unittest.main()
