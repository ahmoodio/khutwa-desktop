"""All remaining content is achievable before exams from the current saved progress."""
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Alerts, Schedule, State, ZONE
from progress import Progress
from test_density_plan import COMPLETIONS

class CompletionDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.before = Schedule(ROOT/'plan-history/schedule-before-completion-audit.json')
        self.after = Schedule(ROOT/'plan-history/schedule-before-focused-days.json')
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'state.json'
        self.now = datetime(2026,12,14,18,35,tzinfo=ZONE)
        self.state = State(self.path,self.before)
        for key,at in COMPLETIONS.items(): self.state.mark(key,True,datetime.fromisoformat(at))
        for key in ('density-v3-P1a','density-v3-M5a'):
            self.state.mark(key,True,self.before.by_id[key].end)
        self.state.set_review('2026-12-11-I2','review','')

    def test_all_eight_subjects_reach_full_credit_before_their_exam(self):
        state = State(self.path,self.after)
        remaining = [e for e in self.after.events if e.is_work and e.id not in self.after.retired_work_ids and e.id not in state.completed]
        self.assertTrue(all(e.start >= self.now for e in remaining))
        exams = [e for e in self.after.events if e.kind == 'exam']
        self.assertEqual(len(exams),8)
        for exam in exams:
            for event in remaining:
                if event.end < exam.start: state.mark(event.id,True,event.end)
            subject = Progress(self.after,state).subjects()[exam.subject]
            self.assertEqual(subject['fraction'],1.0,exam.subject)
            self.assertEqual(subject['done'],subject['total'],exam.subject)
            tasks = [e for e in self.after.events if e.subject == exam.subject and e.kind == 'study' and e.id not in self.after.retired_work_ids]
            self.assertTrue(all(e.end < exam.start for e in tasks))

    def test_total_reaches_100_before_last_exams_and_stays_100_afterward(self):
        state = State(self.path,self.after)
        first_full = None
        for event in self.after.events:
            if event.kind == 'study' and event.id not in self.after.retired_work_ids and event.id not in state.completed:
                self.assertGreaterEqual(event.start,self.now)
                state.mark(event.id,True,event.end)
                if Progress(self.after,state).total()['fraction'] == 1 and first_full is None: first_full=event.end
        self.assertEqual(first_full,datetime(2026,12,27,20,5,tzinfo=ZONE))
        self.assertEqual(Progress(self.after,state).total()['done'],86)
        restored = State(self.path,self.after)
        progress = Progress(self.after,restored)
        progress.badge_states(datetime(2026,12,28,12,31,tzinfo=ZONE))
        self.assertEqual(progress.total()['fraction'],1)
        self.assertTrue(all(row['fraction']==1 for row in progress.subjects().values()))

    def test_saved_personal_data_and_current_credit_remain_identical(self):
        original = json.loads(self.path.read_text())
        restored = State(self.path,self.after); restored.save()
        self.assertEqual(json.loads(self.path.read_text()),original)
        a,b = Progress(self.before,self.state),Progress(self.after,restored)
        self.assertEqual(a.total(),b.total()); self.assertEqual(a.subjects(),b.subjects())
        self.assertEqual(a.streak(self.now),b.streak(self.now))
        self.assertEqual(a.earned_badges(self.now),b.earned_badges(self.now))
        for key in restored.completed: self.assertEqual(self.before.by_id[key],self.after.by_id[key])

    def test_time_passing_and_exams_never_mark_tasks_done(self):
        state=State(self.path,self.after); original=json.loads(self.path.read_text())
        progress=Progress(self.after,state); before=progress.total()
        progress.badge_states(datetime(2026,12,29,12,tzinfo=ZONE))
        self.assertEqual(progress.total(),before)
        self.assertLess(progress.total()['fraction'],1)
        state.save(); self.assertEqual(json.loads(self.path.read_text()),original)

    def test_every_unfinished_curriculum_component_is_active_and_before_its_exam(self):
        active={e.id:e for e in self.after.events}
        exams={e.subject:e for e in self.after.events if e.kind=='exam'}
        self.assertEqual(sum(row['weight'] for row in self.after.progress_catalog),3705)
        for row in self.after.progress_catalog:
            if row['event_id'] in self.state.completed:continue
            self.assertTrue(row['components'])
            self.assertAlmostEqual(sum(p['share'] for p in row['components']),1)
            for part in row['components']:
                event=active[part['event_id']]
                self.assertNotIn(event.id,self.after.retired_work_ids)
                self.assertLess(event.end,exams[event.subject].start)

    def test_only_repeated_review_is_merged_and_no_printed_pages_are_lost(self):
        def pages(text):
            text=text.translate(str.maketrans('٠١٢٣٤٥٦٧٨٩','0123456789')).replace('–','-')
            return {p for a,b in re.findall(r'(\d+)\s*-\s*(\d+)',text) for p in range(int(a),int(b)+1)}
        merged=self.after.data['merged_tasks']
        self.assertEqual(set(merged),{'density-v3-Mrecall','density-v3-Mlaws','density-v3-P10'})
        for event in self.before.events:
            if not event.id.startswith('density-v3-') or event.kind!='study':continue
            target=self.after.by_id[merged.get(event.id,event.id)]
            self.assertEqual(target.subject,event.subject)
            self.assertTrue(pages(event.pages)<=pages(target.pages),event.id)
        # A lesson's scheduled scope is unchanged, including book names in Arabic and English.
        for event in self.before.events:
            if event.id.startswith('density-v3-') and event.kind=='study' and event.id not in merged and event.task_id not in ('Mweak1','Mweak2','P11'):
                self.assertEqual(event.pages,self.after.by_id[event.id].pages)

    def test_recovery_preserves_exams_prayer_breaks_it_hours_and_night_limit(self):
        self.assertEqual([e for e in self.before.events if e.kind=='exam'],[e for e in self.after.events if e.kind=='exam'])
        work=[e for e in self.after.events if e.is_work and e.id not in self.after.retired_work_ids and e.start>=self.now]
        self.assertEqual(sum(e.minutes for e in work if e.subject=='T'),480)
        self.assertEqual(sum(e.minutes for e in work),4840)
        for day in range(14,28):
            tasks=[e for e in work if e.start.day==day]
            self.assertLessEqual(sum(e.minutes for e in tasks),465)
            for e in tasks: self.assertLessEqual(e.end,datetime(2026,12,day,21,tzinfo=ZONE))
            for h,m,duration in ((12,0,30),(15,0,30),(17,20,30),(18,35,30)):
                a=datetime(2026,12,day,h,m,tzinfo=ZONE); b=a+timedelta(minutes=duration)
                self.assertFalse(any(e.start<b and e.end>a for e in tasks))
        self.assertEqual(len([e for e in work if e.start.day==16]),10)

    def test_recovered_session_notifies_at_new_time_without_erasing_alert_history(self):
        state=State(self.path,self.after)
        old=self.before.by_id['density-v3-C3']; new=self.after.by_id[old.id]
        state.announced.add(Alerts.key(old,'start'));state.save()
        notices=Alerts(self.after,state).poll(new.start)
        self.assertIn(Alerts.key(new,'start'),[n.key for n in notices])
        self.assertIn(Alerts.key(old,'start'),state.announced)
        self.assertEqual(Alerts(self.after,State(self.path,self.after)).poll(new.start),[])

if __name__=='__main__':unittest.main()
