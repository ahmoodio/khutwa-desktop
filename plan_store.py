"""Editable plans, validation, backups and history-preserving mutations."""
from copy import deepcopy
from datetime import date, datetime
from dataclasses import asdict
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import os
import shutil
import tempfile
import uuid
import re
from core import Schedule
from subject_units import ensure_catalog,normalize_units,clean_text,CurriculumError,merge_unit_additions


class PlanError(ValueError):pass


def archive_event(data,event_id):
    event=next((e for e in data['events'] if e['id']==event_id),None)
    if event is None:raise PlanError('الجلسة غير موجودة.')
    data['events']=[e for e in data['events'] if e['id']!=event_id]
    archive={e['id']:e for e in data.get('archived_events',[])}
    archive[event_id]=deepcopy(event);data['archived_events']=list(archive.values())
    if event['kind'] in ('study','reserve'):
        data['retired_work_ids']=sorted(set(data.get('retired_work_ids',[]))|{event_id})


def save_subject(data,code,*,name,priority='standard',rank=None,scope='',writing_only=False,units=None,archived=None):
    try:
        name=clean_text(name,'اسم المادة',160,required=True);scope=clean_text(scope,'وصف المادة',4000)
    except CurriculumError as exc:raise PlanError(str(exc)) from exc
    if any(key!=code and not info.get('archived') and info['name'].strip().casefold()==name.strip().casefold()
           for key,info in data['subjects'].items()):raise PlanError('توجد مادة بهذا الاسم بالفعل.')
    if priority not in ('high','standard') or (rank is not None and (not isinstance(rank,int) or isinstance(rank,bool) or rank not in (1,2,3,4,5))):raise PlanError('الأولوية أو رتبة الصعوبة غير صالحة.')
    code=code or 'subject-'+uuid.uuid4().hex[:12]
    if code=='R':raise PlanError('لا يمكن تعديل مادة الاحتياط.')
    old=data['subjects'].get(code,{})
    if archived is not None and not isinstance(archived,bool):raise PlanError('حالة الأرشفة غير صالحة')
    try:normalized=normalize_units(units,old.get('units',[])) if units is not None else deepcopy(old.get('units',[]))
    except CurriculumError as exc:raise PlanError(str(exc)) from exc
    data['subjects'][code]={**old,'name':name.strip(),'priority':priority,'hardness_rank':rank,
                            'difficulty':old.get('difficulty'),'scope':scope.strip(),'archived':old.get('archived',False) if archived is None else archived,'units':normalized,
                            'study_mode':'writing_only' if writing_only else 'full'}
    return code


def remove_subject(data,code):
    if code=='R' or code not in data['subjects']:raise PlanError('لا يمكن إزالة هذه المادة.')
    for event in list(data['events']):
        if event.get('subject')==code:archive_event(data,event['id'])
    data['subjects'][code]['archived']=True


def save_event(data,event_id=None,*,kind,subject,day,start,end,title,pages='',target='',phase='practice',review_only=False):
    original=data;data=deepcopy(data)
    try:
        if len(day)!=10 or not re.fullmatch(r'\d{2}:\d{2}',start) or not re.fullmatch(r'\d{2}:\d{2}',end):raise ValueError()
        zone=ZoneInfo(data['timezone'])
        start_at=datetime.fromisoformat(day+'T'+start).replace(tzinfo=zone)
        end_at=datetime.fromisoformat(day+'T'+end).replace(tzinfo=zone)
    except (ValueError,TypeError,KeyError) as exc:raise PlanError('استخدم تاريخ YYYY-MM-DD ووقت HH:MM مثل 2026-12-20 و08:00.') from exc
    if start_at>=end_at:raise PlanError('وقت النهاية يجب أن يكون بعد البداية في اليوم نفسه.')
    if kind=='reserve' and (end_at-start_at).total_seconds()<300:raise PlanError('احتياط المراجعة يجب ألا يقل عن خمس دقائق.')
    if kind not in ('study','exam','break','reserve'):raise PlanError('نوع الموعد غير صالح.')
    if kind=='study' and phase not in ('book','practice','recall'):raise PlanError('اختر قراءة أو تطبيقًا أو استرجاعًا لنوع التدريب.')
    subject=None if kind=='break' else 'R' if kind=='reserve' else subject
    if kind in ('study','exam') and (subject not in data['subjects'] or data['subjects'][subject].get('archived') or subject=='R'):
        raise PlanError('اختر مادة موجودة.')
    if not title.strip():raise PlanError('اكتب عنوان الجلسة أو الامتحان.')
    old=next((e for e in data['events'] if e['id']==event_id),None)
    if old and (old['kind']!=kind or old.get('subject')!=subject):
        archive_event(data,event_id);event_id=None
    identity=event_id or 'custom-'+uuid.uuid4().hex
    event=dict(id=identity,kind=kind,subject=subject,start=start_at.isoformat(),end=end_at.isoformat(),
               title=title.strip(),pages=pages.strip(),target=target.strip(),review_only=bool(review_only and kind=='study'))
    for other in data['events']:
        if other['id']==identity:continue
        if start_at<datetime.fromisoformat(other['end']) and end_at>datetime.fromisoformat(other['start']):
            raise PlanError('الموعد يتداخل مع «'+other['title']+'» في '+other['start'][:10]+'.')
        if kind=='exam' and other['kind']=='exam' and other.get('subject')==subject:
            raise PlanError('لهذه المادة امتحان موجود؛ عدّل موعده بدل إضافة امتحان آخر.')
    data['events']=[e for e in data['events'] if e['id']!=identity]+[event]
    data.setdefault('tailoring',{}).setdefault('phases',{})[identity]=phase
    original.clear();original.update(data)
    return identity


def blank_plan(data):
    for event in list(data['events']):archive_event(data,event['id'])
    for code,subject in data['subjects'].items():
        if code!='R':subject['archived']=True
    data['title']='خطة مذاكرتي';data['student_label']=''


def normalize_plan(document):
    data=ensure_catalog(deepcopy(document))
    for subject in data['subjects'].values():
        if 'units' in subject:
            try:subject['units']=normalize_units(subject['units'])
            except CurriculumError as exc:raise PlanError(str(exc)) from exc
    try:
        first=date.fromisoformat(data['start_date']);last=date.fromisoformat(data['end_date'])
        zone=ZoneInfo(data['timezone'])
    except (ValueError,KeyError,TypeError) as exc:raise PlanError('تواريخ الخطة أو المنطقة الزمنية غير صالحة.') from exc
    if last<first or (last-first).days>365:raise PlanError('اختر بداية ونهاية بترتيب صحيح، ولمدة لا تزيد عامًا.')
    if not data.get('title','').strip():raise PlanError('اكتب عنوان الخطة.')
    data['subjects'].setdefault('R',dict(name='احتياط',difficulty=None,scope=''))
    exams={}
    for event in data['events']:
        try:
            start=datetime.fromisoformat(event['start']);end=datetime.fromisoformat(event['end'])
            if start.tzinfo is None or end.tzinfo is None:raise ValueError()
        except (ValueError,KeyError,TypeError) as exc:raise PlanError('توقيت أحد المواعيد غير صالح.') from exc
        if start>=end or start.astimezone(zone).date()!=end.astimezone(zone).date():raise PlanError('كل جلسة يجب أن تبدأ وتنتهي في اليوم نفسه بترتيب صحيح.')
        if event['kind']=='reserve' and (end-start).total_seconds()<300:raise PlanError('احتياط المراجعة يجب ألا يقل عن خمس دقائق.')
        if not first<=start.astimezone(zone).date()<=last:raise PlanError('موعد «'+event['title']+'» خارج فترة الخطة. عدّل الفترة أو الموعد.')
        code=event.get('subject')
        if code is not None and (code not in data['subjects'] or data['subjects'][code].get('archived')):
            raise PlanError('إحدى الجلسات مرتبطة بمادة غير موجودة أو مؤرشفة.')
        if event['kind'] in ('study','exam') and (not code or code=='R'):raise PlanError('اختر مادة لكل جلسة دراسة أو امتحان.')
        if event['kind']=='exam':
            if code in exams:raise PlanError('يوجد أكثر من امتحان للمادة نفسها.')
            exams[code]=event
    for event in data['events']:
        exam=exams.get(event.get('subject'))
        if event['kind']=='study' and exam and datetime.fromisoformat(event['end'])>datetime.fromisoformat(exam['start']):
            raise PlanError('جلسة «'+event['title']+'» تأتي بعد امتحان مادتها. عدّل توقيتها أو توقيت الامتحان.')
    data['events'].sort(key=lambda e:e['start'])
    data['progress_catalog']=[dict(event_id=e['id'],weight=(datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['start'])).total_seconds()/60,components=[])
                              for e in data['events'] if e['kind']=='study' and not e.get('review_only')]
    data['historical_day_tasks']={}
    data['tailoring']={**data.get('tailoring',{}),'customized':True,'progress_basis':'current_plan'}
    data['plan_notice']='خطتك المخصصة · اختر جلسة لتسجيل إنجازها أو مراجعتها.'
    data['day_notes']={};data['notes']=['خطة مخصصة من إعدادات التطبيق.']
    data['completion_deadlines']={code:dict(exam_start=exam['start'],last_study=max(
        (e['end'] for e in data['events'] if e['kind']=='study' and e.get('subject')==code),default=exam['start'])) for code,exam in exams.items()}
    return data


class PlanStore:
    def __init__(self,default_path,data_dir):
        self.default_path=Path(default_path);self.root=Path(data_dir);self.path=self.root/'schedule.json'

    def current_path(self):return self.path if self.path.exists() else self.default_path

    def read(self):return ensure_catalog(json.loads(self.current_path().read_text(encoding='utf-8')))

    def validate(self,data):
        normalized=normalize_plan(data)
        self.root.mkdir(parents=True,exist_ok=True)
        descriptor,name=tempfile.mkstemp(dir=self.root,prefix='.plan-check-',suffix='.json')
        try:
            with os.fdopen(descriptor,'w',encoding='utf-8') as stream:json.dump(normalized,stream,ensure_ascii=False)
            try:Schedule(Path(name))
            except (ValueError,TypeError,KeyError) as exc:raise PlanError('تحقق من المواعيد؛ توجد جلسة متداخلة أو بيانات غير صالحة: '+str(exc)) from exc
        finally:Path(name).unlink(missing_ok=True)
        return normalized

    def save(self,data,live_schedule=None):
        data=deepcopy(data)
        if live_schedule:
            for index,event in enumerate(data.get('archived_events',[])):
                live=live_schedule.by_id.get(event['id'])
                if event['kind']=='reserve' and live and live.kind=='study':
                    saved=asdict(live)
                    saved['start']=live.start.isoformat();saved['end']=live.end.isoformat()
                    data['archived_events'][index]=saved
        normalized=self.validate(data)
        backup=self.root/'plan-backups';backup.mkdir(exist_ok=True)
        shutil.copy2(self.current_path(),backup/('schedule-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.json'))
        descriptor,name=tempfile.mkstemp(dir=self.root,prefix='.plan-',suffix='.json')
        try:
            with os.fdopen(descriptor,'w',encoding='utf-8') as stream:
                json.dump(normalized,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
            os.replace(name,self.path)
        finally:Path(name).unlink(missing_ok=True)
        return Schedule(self.path)


def restore_subject(data,code):
    subject=data['subjects'].get(code)
    if code=='R' or not subject:raise PlanError('المادة غير موجودة')
    if any(c!=code and not s.get('archived') and s['name'].strip().casefold()==subject['name'].strip().casefold() for c,s in data['subjects'].items()):
        raise PlanError('توجد مادة نشطة بهذا الاسم؛ عدّل الاسم قبل الاستعادة')
    subject['archived']=False


def curriculum_proposals(base,result):
    if not isinstance(result,dict) or not isinstance(result.get('subjects'),list) or not 1<=len(result['subjects'])<=20:
        raise PlanError('يجب أن يتضمن الاقتراح من مادة واحدة إلى 20 مادة')
    draft=deepcopy(base);rows=[];seen=set()
    for raw in result['subjects']:
        if not isinstance(raw,dict):raise PlanError('بيانات مادة مقترحة غير صالحة')
        name=raw.get('name','')
        if not isinstance(name,str) or not name.strip() or name.strip().casefold() in seen:raise PlanError('اسم المادة مفقود أو مكرر في الاقتراح')
        seen.add(name.strip().casefold())
        matches=[c for c,s in draft['subjects'].items() if c!='R' and s['name'].strip().casefold()==name.strip().casefold()]
        if len(matches)>1:raise PlanError('يوجد أكثر من سجل للمادة؛ عدّل الأسماء قبل الاستيراد')
        code=matches[0] if matches else None
        mode=raw.get('study_mode','full')
        if mode not in ('full','writing_only'):raise PlanError('طريقة المذاكرة غير صالحة')
        rank=raw.get('hardness_rank',0)
        if isinstance(rank,bool):raise PlanError('رتبة الصعوبة غير صالحة')
        old=draft['subjects'].get(code,{})
        try:units=merge_unit_additions(old.get('units',[]),raw.get('units',[])) if code else raw.get('units',[])
        except CurriculumError as exc:raise PlanError(str(exc)) from exc
        identity=save_subject(draft,code,name=name,priority=old.get('priority',raw.get('priority','standard')),
                              rank=old.get('hardness_rank') if code else None if rank==0 else rank,
                              scope=old.get('scope') or raw.get('scope',''),writing_only=(old.get('study_mode','full') if code else mode)=='writing_only',units=units)
        rows.append(dict(code=identity,existing=code is not None,**deepcopy(draft['subjects'][identity])))
    return rows


def merge_curriculum(base,proposals,selected,activate):
    if not isinstance(selected,list) or not selected or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<len(proposals) for i in selected) or len(set(selected))!=len(selected):
        raise PlanError('اختر مادة واحدة على الأقل من الاقتراح')
    if not isinstance(activate,list) or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<len(proposals) for i in activate):
        raise PlanError('اختيار تفعيل المواد غير صالح')
    draft=deepcopy(base)
    for i in selected:
        row=proposals[i]
        save_subject(draft,row['code'],name=row['name'],priority=row['priority'],rank=row.get('hardness_rank'),scope=row.get('scope',''),
                     writing_only=row.get('study_mode')=='writing_only',units=row.get('units',[]),archived=i not in activate)
    return draft
