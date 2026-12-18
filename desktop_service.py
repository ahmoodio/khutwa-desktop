"""Platform-neutral application API shared by the new desktop UI and tests."""
from copy import deepcopy
from dataclasses import asdict
from datetime import date,datetime,timedelta
from pathlib import Path
import html
import os
import threading

from app_version import VERSION
from core import Schedule,State,ManualTimer,Alerts,ZONE
from progress import Progress
from study_plan import WeakReviewPlanner,exam_countdown
from floating_model import snapshot as timer_snapshot,session_command
from portable_data import prepare_data_dir
from plan_store import PlanStore,PlanError,save_subject,remove_subject,save_event,archive_event,blank_plan,restore_subject,curriculum_proposals,merge_curriculum
from exam_resources import ResourceLibrary,ARCHIVE_URL,practice_task
from archive_fetch import ArchiveClient
from gemini_planner import generate,draft_from_response,DEFAULT_MODEL,GeminiError,generate_subjects
from api_secrets import remember_key,recalled_key,forget_key
from daily_planner import day_info,all_days,settings as planning_settings,update_settings,update_day,rebuild


class DesktopService:
    def __init__(self,asset_root,data_root=None,clock=None):
        self.assets=Path(asset_root)
        self.data=Path(data_root) if data_root else prepare_data_dir(self.assets)
        self.data.mkdir(parents=True,exist_ok=True)
        self.store=PlanStore(self.assets/'schedule.json',self.data)
        self.clock=clock or (lambda:datetime.now(ZONE))
        self.lock=threading.RLock()
        self.draft=None;self.dirty=False;self.candidate=None;self.candidate_base=None
        self.curriculum_candidate=None;self.curriculum_base=None;self.ai_kind=None
        self.planning_cache=None;self.day_cache={}
        self.api_key='';self.model=DEFAULT_MODEL;self.ai_busy=False;self.cancel_ai=threading.Event()
        self.archive=ArchiveClient(self.data/'exam-resources/archive-cache')
        self.reload()

    def reload(self):
        with self.lock:
            self.planning_cache=None;self.day_cache={}
            self.schedule=Schedule(self.store.current_path())
            self.state=State(self.data/'state.json',self.schedule)
            self.weak=WeakReviewPlanner(self.schedule,self.state)
            self.weak.refresh(self.clock())
            self.alerts=Alerts(self.schedule,self.state)
            self.library=ResourceLibrary(self.data/'exam-resources',{c:s for c,s in self.schedule.subjects.items() if c!='R'})

    def draft_data(self):
        if self.draft is None:self.draft=self.store.read()
        return deepcopy(self.draft)

    def event_json(self,event):
        value=asdict(event);value['start']=event.start.isoformat();value['end']=event.end.isoformat()
        value.update(minutes=event.minutes,name=self.schedule.name(event),completed=event.id in self.state.completed,
                     review=self.state.review_for(event.id),retired=event.id in self.schedule.retired_work_ids,
                     phase=self.schedule.data.get('tailoring',{}).get('phases',{}).get(event.id,'practice'))
        return value

    def snapshot(self,day=None):
        with self.lock:
            now=self.clock();self.weak.refresh(now)
            selected=date.fromisoformat(day) if day else now.date()
            selected=max(self.schedule.start_date,min(self.schedule.end_date,selected))
            analytics=Progress(self.schedule,self.state)
            streak=analytics.streak(now);day_stats=analytics.day(selected,now)
            subject_stats=analytics.subjects()
            subjects=[{'code':code,**{k:v for k,v in info.items() if k!='units'},'unit_count':len(info.get('units',[])),**subject_stats.get(code,{})} for code,info in self.schedule.subjects.items() if code!='R' and not info.get('archived')]
            exams=[dict(self.event_json(e),countdown=exam_countdown(e,now)) for e in self.schedule.events if e.kind=='exam']
            badges=[dict(**{k:v for k,v in item.items() if k!='badge'},badge=asdict(item['badge'])) for item in analytics.badge_states(now)]
            records=[dict(event=self.event_json(r['event']),at=r['at'],kind=r['kind']) for r in analytics.records(now)[:20]]
            calendar=[]
            for i in range((self.schedule.end_date-self.schedule.start_date).days+1):
                d=self.schedule.start_date+timedelta(days=i)
                calendar.append(dict(date=d.isoformat(),count=streak['counts'].get(d,0),planned=d in analytics.planned_days))
            day_key=selected.isoformat()
            if day_key not in self.day_cache:self.day_cache[day_key]=day_info(self.schedule.data,selected)
            return dict(version=VERSION,revision=self.state.revision,now=now.isoformat(),title=self.schedule.data['title'],caption=self.schedule.data.get('student_label','الصف الحادي عشر · السيب'),
                        first=self.schedule.start_date.isoformat(),last=self.schedule.end_date.isoformat(),day=selected.isoformat(),
                        timer=timer_snapshot(self.schedule,self.state,now,dark=self.state.data['theme']!='light'),
                        daily=day_stats,total=analytics.total(),subjects=subjects,exams=exams,
                        events=[self.event_json(e) for e in self.schedule.on(selected)],
                        streak={k:v for k,v in streak.items() if k!='counts'},calendar=calendar,badges=badges,records=records,day_info=deepcopy(self.day_cache[day_key]),
                        revisit=[dict(event=self.event_json(e),reason=reason) for e,reason in analytics.revisit(now)],
                        waiting=len(self.weak.waiting),settings={k:self.state.data[k] for k in ('theme','notifications','sound','background','floating_enabled','floating_above')},
                        completed=sorted(self.state.completed),draft_dirty=self.dirty,has_api_key=bool(self.api_key or os.environ.get('GEMINI_API_KEY')),
                        model=self.model,archive_url=ARCHIVE_URL)

    def ai_generate(self,args):
        with self.lock:
            if self.ai_busy:raise GeminiError('يوجد طلب توليد قيد التنفيذ.')
            self.ai_busy=True;self.ai_kind='schedule';self.cancel_ai.clear();self.candidate=None;self.candidate_base=None
            base=self.draft_data();key=(args.get('key') or self.api_key or os.environ.get('GEMINI_API_KEY','')).strip()
            self.api_key=key;self.model=args.get('model',self.model).strip().removeprefix('models/')
            model=self.model
        try:
            result=generate(base,api_key=key,instructions=args.get('instructions',''),model=model,keep_breaks=args.get('keep_breaks',True))
            candidate=draft_from_response(base,result,self.store,args.get('keep_breaks',True))
            note=''
            if args.get('remember'):
                try:remember_key(self.data,key)
                except Exception:note='بقي المفتاح في ذاكرة الجلسة؛ خزنة النظام غير متاحة.'
            with self.lock:
                if self.cancel_ai.is_set():raise GeminiError('أُلغيت المسودة؛ لم تتغير خطتك.')
                self.candidate=candidate;self.candidate_base=base
            return dict(summary=result.get('summary',''),note=note,events=candidate['events'],subjects=candidate['subjects'])
        finally:
            with self.lock:self.ai_busy=False;self.ai_kind=None

    def generate_curriculum(self,args):
        with self.lock:
            if self.ai_busy:raise GeminiError('يوجد طلب Gemini قيد التنفيذ؛ انتظر أو ألغِ الطلب الحالي')
            self.ai_busy=True;self.ai_kind='curriculum';self.cancel_ai.clear()
            self.curriculum_candidate=None;self.curriculum_base=None
            base=self.draft_data()
            self.api_key=(args.get('key') or self.api_key or os.environ.get('GEMINI_API_KEY','')).strip()
            self.model=args.get('model',self.model).strip().removeprefix('models/')
            key=self.api_key;model=self.model
        try:
            result=generate_subjects(base,api_key=key,instructions=args.get('instructions',''),model=model)
            proposals=curriculum_proposals(base,result)
            note=''
            if args.get('remember'):
                try:remember_key(self.data,key)
                except Exception:note='المفتاح متاح للجلسة؛ خزنة النظام غير متاحة'
            with self.lock:
                if self.cancel_ai.is_set():raise GeminiError('أُلغي اقتراح المواد؛ لم تتغير الخطة')
                self.curriculum_candidate=proposals;self.curriculum_base=base
            return dict(summary=str(result.get('summary',''))[:2000],subjects=proposals,note=note)
        finally:
            with self.lock:self.ai_busy=False;self.ai_kind=None

    def dispatch(self,command,args=None):
        args=args or {}
        if command=='ai_generate':return self.ai_generate(args)
        if command=='curriculum_generate':return self.generate_curriculum(args)
        if command=='archive_fetch':return self.archive.fetch(args.get('url',ARCHIVE_URL))
        if command=='download_pdf':
            return self.archive.download(args['url'],self.library,subject=args['subject'],title=args.get('title',''),kind=args.get('kind','paper'),year=args.get('year','2025-2026'))
        if command=='ai_key_load':
            self.api_key=recalled_key(self.data)
            return dict(available=bool(self.api_key))
        if command=='ai_forget':
            self.api_key='';forget_key(self.data);return True
        if command=='ai_cancel':self.cancel_ai.set();return True
        with self.lock:
            now=self.clock()
            if command=='snapshot':return self.snapshot(args.get('day'))
            if command=='timer_action':
                ok,message=session_command(self.schedule,self.state,now,args['action'],args['token'])
                if not ok:raise ValueError(message)
                return message
            if command=='complete':
                self.state.mark(args['id'],bool(args['completed']),now);return True
            if command=='review':
                self.state.set_review(args['id'],args.get('confidence','unset'),args.get('note',self.state.review_for(args['id']).get('note','')));self.weak.refresh(now);return True
            if command=='manual_start':
                self.state.manual=ManualTimer.start(self.schedule.by_id[args['id']],now);self.state.save();return True
            if command=='manual_exit':self.state.manual=None;self.state.save();return True
            if command=='settings':
                for key in ('notifications','sound','background','floating_enabled','floating_above'):
                    if key in args:self.state.data[key]=bool(args[key])
                if args.get('theme') in ('system','light','dark'):self.state.data['theme']=args['theme']
                self.state.save();return True
            if command=='draft_get':return self.draft_data()
            if command=='draft_reset':
                saved=self.store.read()
                self.cancel_ai.set();self.candidate=None;self.candidate_base=None;self.curriculum_candidate=None;self.curriculum_base=None
                self.draft=saved;self.dirty=False;self.planning_cache=None
                return self.draft_data()
            if command=='draft_settings':
                self.draft_data()
                for key in ('title','student_label','start_date','end_date'):
                    if key in args:self.draft[key]=str(args[key]).strip()
                self.dirty=True;self.planning_cache=None;return True
            if command=='planning_get':
                if self.planning_cache is None:
                    draft=self.draft_data();self.planning_cache=dict(settings=planning_settings(draft),days=all_days(draft))
                return deepcopy(self.planning_cache)
            if command=='planning_settings':
                self.draft_data();update_settings(self.draft,args);self.dirty=True;self.planning_cache=None;return True
            if command=='planning_day':
                self.draft_data();update_day(self.draft,args['day'],args['values']);self.dirty=True;self.planning_cache=None;return True
            if command=='auto_plan':
                weak={self.schedule.by_id[key].subject for key,row in self.state.reviews.items() if key in self.schedule.by_id and row.get('confidence') in ('review','difficult')}
                protected=set(self.state.completed)
                if self.state.manual:protected.add(self.state.manual.event_id)
                candidate=rebuild(self.draft_data(),self.store,now=now,completed=protected,only_day=args.get('day'),weak_subjects=weak)
                self.draft=candidate;self.dirty=True;self.planning_cache=None;return self.draft_data()
            if command=='draft_blank':self.draft_data();blank_plan(self.draft);self.dirty=True;self.planning_cache=None;return self.draft_data()
            if command=='subject_save':
                self.draft_data();code=save_subject(self.draft,**args);self.dirty=True;self.planning_cache=None;return code
            if command=='subject_remove':self.draft_data();remove_subject(self.draft,args['code']);self.dirty=True;self.planning_cache=None;return True
            if command=='subject_restore':self.draft_data();restore_subject(self.draft,args['code']);self.dirty=True;self.planning_cache=None;return True
            if command=='event_save':self.draft_data();identity=save_event(self.draft,**args);self.dirty=True;self.planning_cache=None;return identity
            if command=='event_remove':self.draft_data();archive_event(self.draft,args['id']);self.dirty=True;self.planning_cache=None;return True
            if command=='curriculum_clear':
                if self.ai_kind=='curriculum':self.cancel_ai.set()
                self.curriculum_candidate=None;self.curriculum_base=None
                return True
            if command=='curriculum_accept':
                if self.curriculum_candidate is None:raise PlanError('ولّد اقتراح المواد أولًا')
                if self.draft_data()!=self.curriculum_base:raise PlanError('تغيّرت المسودة أثناء المراجعة؛ ولّد اقتراحًا جديدًا لحماية تعديلاتك')
                draft=merge_curriculum(self.draft_data(),self.curriculum_candidate,args.get('selected'),args.get('activate',[]))
                self.draft=draft;self.dirty=True;self.planning_cache=None
                self.curriculum_candidate=None;self.curriculum_base=None
                return self.draft_data()
            if command=='ai_accept':
                if self.candidate is None:raise ValueError('ولّد مسودة صالحة أولًا.')
                if self.candidate_base is not None and self.draft_data()!=self.candidate_base:raise PlanError('تغيّرت المسودة؛ أعد التوليد لحماية تعديلاتك')
                self.draft=deepcopy(self.candidate);self.dirty=True;self.planning_cache=None;return self.draft_data()
            if command=='draft_save':
                if self.ai_busy:raise ValueError('انتظر انتهاء التوليد أولًا.')
                self.state.save();self.store.save(self.draft_data(),self.schedule);self.reload()
                self.draft=self.store.read();self.dirty=False;return True
            if command=='resources':
                return dict(records=self.library.records(),subjects=self.schedule.subjects,warning=self.library.warning)
            if command=='resource_mark':self.library.mark_practiced(args['id'],args['practiced']);return True
            if command=='resource_remove':return self.library.remove(args['id'])
            if command=='resource_restore':self.library.restore(args['record']);return True
            if command=='practice_resource':
                task=practice_task(self.schedule,self.state,args['subject'],now)
                if task is None:raise ValueError('لا توجد جلسة تطبيق غير مكتملة قبل امتحان هذه المادة.')
                self.state.manual=ManualTimer.start(task,now);self.state.save();return True
            raise ValueError('إجراء غير معروف.')

    def import_pdf(self,path,args,source_url=None):
        record=self.library.import_pdf(path,subject=args['subject'],title=args.get('title',''),kind=args.get('kind','paper'),year=args.get('year','2025-2026'))
        return self.library.set_source(record['id'],source_url,'browser_download') if source_url else record

    def report_html(self):
        esc=html.escape
        rows=[]
        for event in self.schedule.events:
            if event.kind=='break':continue
            rows.append('<tr><td>'+esc(event.start.date().isoformat())+'</td><td dir="ltr">'+event.start.strftime('%H:%M')+'–'+event.end.strftime('%H:%M')+'</td><td>'+esc(self.schedule.name(event))+'</td><td>'+esc(event.title)+'</td><td>'+esc(event.pages)+'</td></tr>')
        return '<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><style>body{font:14px Tahoma,sans-serif;color:#1d2923;padding:24px}h1{font-size:26px}table{border-collapse:collapse;width:100%}th,td{padding:10px;border-bottom:1px solid #ddd;text-align:start}thead{display:table-header-group}tr{break-inside:avoid}@page{size:A4;margin:16mm}</style><h1>'+esc(self.schedule.data['title'])+'</h1><p>'+self.schedule.start_date.isoformat()+' – '+self.schedule.end_date.isoformat()+' · بتوقيت عُمان</p><table><thead><tr><th>التاريخ</th><th>الوقت</th><th>المادة</th><th>الجلسة</th><th>الكتاب</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></html>'
