"""Exam-aware daily sections and a deterministic, reviewable timetable draft."""
from copy import deepcopy
from subject_units import unit_focus
from datetime import date,datetime,timedelta
from math import floor
from plan_store import archive_event,PlanError
from prayer_times import prayers,minute,stamp,CITIES,NAMES

DEFAULTS=dict(city='seeb',start='08:00',end='21:00',daily_minutes=360,exam_minutes=300,
              weekend_minutes=210,prayer_minutes=25,friday_minutes=60,recovery_minutes=90,exam_buffer=45,days={})


def settings(data):
    cfg={**deepcopy(DEFAULTS),**data.get('planning',{})}
    if cfg['city'] not in CITIES:raise PlanError('اختر السيب أو مسقط')
    if minute(cfg['start'])>=minute(cfg['end']):raise PlanError('وقت نهاية اليوم يجب أن يلي بدايته')
    for key,low,high in [('daily_minutes',30,600),('exam_minutes',0,480),('weekend_minutes',0,480),
                         ('prayer_minutes',10,60),('friday_minutes',30,120),('recovery_minutes',30,180),('exam_buffer',20,120)]:
        value=cfg[key]
        if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise PlanError('قيمة غير صالحة: '+key)
    if not isinstance(cfg['days'],dict):raise PlanError('إعدادات الأيام غير صالحة')
    return cfg


def dates(data):
    first=date.fromisoformat(data['start_date']);last=date.fromisoformat(data['end_date'])
    for i in range((last-first).days+1):yield first+timedelta(days=i)


def day_info(data,day):
    cfg=settings(data);override=cfg['days'].get(day.isoformat(),{})
    times=prayers(day,cfg['city'],override.get('prayers'),data['timezone'],cfg['prayer_minutes'],cfg['friday_minutes'])
    exams=sorted((x for x in data['events'] if x['kind']=='exam'),key=lambda x:x['start'])
    today=[x for x in exams if x['start'][:10]==day.isoformat()]
    upcoming=[x for x in exams if x['start'][:10]>day.isoformat()]
    priorities=[]
    manual=override.get('priorities',[])
    if not isinstance(manual,list) or any(not isinstance(c,str) or c not in data['subjects'] or data['subjects'][c].get('archived') or c=='R' for c in manual):raise PlanError('أولوية يومية غير صالحة')
    for exam in upcoming:
        code=exam['subject'];subject=data['subjects'][code]
        if subject.get('archived'):continue
        days=(date.fromisoformat(exam['start'][:10])-day).days
        rank=subject.get('hardness_rank') or 6
        weight=(1.7 if subject.get('priority')=='high' else .75)*(1+(6-rank)*.12)/(days+.5)**1.4
        if code in manual:weight*=2+(len(manual)-manual.index(code))*.15
        priorities.append(dict(subject=code,name=subject['name'],days=days,exam=exam['start'],rank=subject.get('hardness_rank'),
                               high=subject.get('priority')=='high',manual=code in manual,weight=weight,
                               writing_only=subject.get('study_mode')=='writing_only',
                               reason='امتحان غدًا' if days==1 else 'امتحان بعد '+str(days)+' أيام'))
    priorities.sort(key=lambda x:(x['days'],not x['manual'],manual.index(x['subject']) if x['manual'] else 999,not x['high'],x['rank'] or 99))
    weekend=day.weekday() in (4,5)
    recovery_weekend=weekend and bool(exams) and day.isoformat()>=exams[0]['start'][:10]
    budget=cfg['exam_minutes'] if today else cfg['weekend_minutes'] if recovery_weekend else cfg['daily_minutes']
    budget=override.get('minutes',budget)
    start=override.get('start',cfg['start']);end=override.get('end',cfg['end'])
    if minute(start)>=minute(end):raise PlanError('وقت نهاية اليوم يجب أن يلي بدايته')
    if isinstance(budget,bool) or not isinstance(budget,int) or not 0<=budget<=600:raise PlanError('مدة دراسة اليوم بين 0 و600 دقيقة')
    if not isinstance(manual,list) or any(c not in data['subjects'] or data['subjects'][c].get('archived') or c=='R' for c in manual):raise PlanError('أولوية يومية غير صالحة')
    return dict(date=day.isoformat(),weekend=weekend,recovery_weekend=recovery_weekend,rest=bool(override.get('rest',False)),note=str(override.get('note',''))[:400],
                start=start,end=end,budget=budget,prayers=times,exams=today,priorities=priorities,
                next_exam=upcoming[0] if upcoming else None,custom=bool(override))


def all_days(data):return [day_info(data,d) for d in dates(data)]


def update_settings(data,values):
    candidate=deepcopy(data)
    cfg=settings(data)
    for key in DEFAULTS:
        if key!='days' and key in values:cfg[key]=values[key]
    candidate['planning']=cfg;settings(candidate)
    for day in dates(candidate):day_info(candidate,day)
    data['planning']=cfg


def update_day(data,value,changes):
    day=date.fromisoformat(value)
    if not data['start_date']<=value<=data['end_date']:raise PlanError('اليوم خارج فترة الخطة')
    candidate=deepcopy(data);cfg=settings(candidate)
    override={k:v for k,v in changes.items() if k in ('start','end','minutes','rest','note','priorities','prayers')}
    cfg['days'][value]={**cfg['days'].get(value,{}),**override};candidate['planning']=cfg;day_info(candidate,day)
    data['planning']=cfg


def subtract(left,right,busy):
    cursor=left
    for a,b in sorted(busy):
        if b<=cursor or a>=right:continue
        if a>cursor:yield cursor,min(a,right)
        cursor=max(cursor,b)
        if cursor>=right:return
    if cursor<right:yield cursor,right


def validate_prayer_conflicts(data):
    """AI drafts cannot place study/reserve time across a configured prayer break."""
    for info in all_days(data):
        for row in data['events']:
            if row['kind'] not in ('study','reserve') or row['start'][:10]!=info['date']:continue
            for prayer in info['prayers']['items']:
                if row['start']<prayer['end'] and row['end']>prayer['start']:
                    raise PlanError('جلسة «'+row['title']+'» تتداخل مع صلاة '+prayer['name']+'؛ عدّل المسودة')


def rebuild(data,store,*,now,completed=(),only_day=None,weak_subjects=()):
    """Keep exams, elapsed work and completed IDs; regenerate selected future work."""
    draft=deepcopy(data);cfg=settings(draft);zone=data['timezone']
    source_work=[e for e in data['events'] if e['kind']=='study' and e['id'] not in data.get('retired_work_ids',[])]
    source_phases=data.get('tailoring',{}).get('phases',{})
    targets={only_day} if only_day else {d.isoformat() for d in dates(draft)}
    if not targets.issubset({d.isoformat() for d in dates(draft)}):raise PlanError('اليوم خارج فترة الخطة')
    completed=set(completed);weak_subjects=set(weak_subjects)
    for row in list(draft['events']):
        if row['start'][:10] in targets and row['kind']!='exam' and row['id'] not in completed and datetime.fromisoformat(row['start'])>=now:
            archive_event(draft,row['id'])
    phases=draft.setdefault('tailoring',{}).setdefault('phases',{})
    import uuid
    def add(left,right,kind,code,title,target='',phase='practice',review=False):
        if right<=left:return
        identity='daily-'+uuid.uuid4().hex
        row=dict(id=identity,kind=kind,subject=code,title=title,target=target,pages='',
                 start=left.isoformat(),end=right.isoformat(),review_only=review)
        draft['events'].append(row);phases[identity]=phase
        return row
    for day in dates(draft):
        if day.isoformat() not in targets or day<now.astimezone(stamp(day,0,zone).tzinfo).date():continue
        info=day_info(draft,day)
        existing=[(datetime.fromisoformat(e['start']),datetime.fromisoformat(e['end'])) for e in draft['events'] if e['start'][:10]==day.isoformat()]
        prayer_busy=[(datetime.fromisoformat(p['start']),datetime.fromisoformat(p['end'])) for p in info['prayers']['items']]
        # Add visible prayer events where a fixed exam or preserved work does not occupy them.
        for prayer,(left,right) in zip(info['prayers']['items'],prayer_busy):
            if left>=now and not any(left<b and right>a for a,b in existing):
                add(left,right,'break',None,'صلاة '+prayer['name'],'وقت محجوز للصلاة · '+info['prayers']['method'])
                existing.append((left,right))
        for exam in info['exams']:
            start=datetime.fromisoformat(exam['start']);end=datetime.fromisoformat(exam['end'])
            buffer=start-timedelta(minutes=cfg['exam_buffer'])
            for left,right in subtract(max(now,buffer),start,existing):
                add(left,right,'break',None,'تجهيز ووصول للامتحان');existing.append((left,right))
            subject=draft['subjects'][exam['subject']]
            length=5 if subject.get('study_mode')=='writing_only' else 20
            left=buffer-timedelta(minutes=length)
            if left>=now and left>=stamp(day,360,zone) and not any(left<b and buffer>a for a,b in existing+prayer_busy):
                add(left,buffer,'study',exam['subject'],'فحص كتابة خفيف قبل الامتحان' if length==5 else 'استرجاع خفيف قبل الامتحان',
                    'راجع ورقة مألوفة دون موضوع جديد',phase='practice' if length==5 else 'recall',review=True)
                existing.append((left,buffer))
            recovery=end+timedelta(minutes=cfg['recovery_minutes'])
            for left,right in list(subtract(max(now,end),recovery,existing)):
                add(left,right,'break',None,'تعافٍ وغداء بعد الامتحان');existing.append((left,right))
        left=max(now,stamp(day,minute(info['start']),zone));right=stamp(day,minute(info['end']),zone)
        if info['exams']:
            left=max(left,max(datetime.fromisoformat(e['end'])+timedelta(minutes=cfg['recovery_minutes']) for e in info['exams']))
        if left>=right or info['rest']:continue
        gaps=list(subtract(left,right,existing+prayer_busy))
        # Split long open stretches, allowing a short movement break after 50 minutes.
        slots=[]
        for a,b in gaps:
            while (b-a).total_seconds()>=300:
                end=min(b,a+timedelta(minutes=50));slots.append([a,end]);a=end+timedelta(minutes=5)
        already=sum((datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['start'])).total_seconds()/60 for e in draft['events']
                    if e['kind']=='study' and e['start'][:10]==day.isoformat() and not e.get('review_only'))
        budget=min(max(0,info['budget']-int(already)),sum(int((b-a).total_seconds()/60) for a,b in slots))
        nonwriting=[x for x in info['priorities'] if not x['writing_only']]
        candidates=[x for x in nonwriting if x['high'] or x['days']<=2]
        if not candidates:candidates=nonwriting
        writing=[x for x in info['priorities'] if x['writing_only'] and x['days']<=2]
        allocations=[(x,min(20,budget)) for x in writing[:1]]
        remaining=budget-sum(v for _,v in allocations)
        weights={x['subject']:x['weight']*(1.6 if x['subject'] in weak_subjects else 1) for x in candidates}
        if candidates and candidates[0]['days']==1:
            code=candidates[0]['subject'];weights[code]=max(weights[code],max(weights.values())*1.2)
        total=sum(weights.values())
        if total:
            floors=[min(40 if x['high'] or x['days']==1 else 10,5*floor(remaining/max(1,len(candidates))/5)) for x in candidates]
            spare=remaining-sum(floors)
            amounts=[base+5*floor(spare*weights[x['subject']]/total/5) for x,base in zip(candidates,floors)]
            amounts[0]+=5*floor((remaining-sum(amounts))/5)
            allocations+=[(x,v) for x,v in zip(candidates,amounts) if v>=5]
        allocations.sort(key=lambda x:x[0]['days'])
        index=0
        for priority,amount in allocations:
            code=priority['subject'];name=priority['name']
            focus=unit_focus(draft['subjects'][code],max(date.fromisoformat(data['start_date']),now.astimezone(stamp(day,0,zone).tzinfo).date()),date.fromisoformat(priority['exam'][:10]),day)
            stages=[('practice',amount,'كتابة قصيرة وتصحيح')] if priority['writing_only'] else [
                ('book',5*floor(amount*.3/5),'الكتاب: مفاهيم وأمثلة'),
                ('practice',amount-5*floor(amount*.3/5)-5*max(1,floor(amount*.15/5)),'تطبيق وأسئلة'),
                ('recall',5*max(1,floor(amount*.15/5)),'استرجاع دون كتاب')]
            for phase,minutes,title in stages:
                while minutes>0 and index<len(slots):
                    a,b=slots[index];room=int((b-a).total_seconds()/60);chunk=min(minutes,room)
                    if chunk<=0:index+=1;continue
                    end=a+timedelta(minutes=chunk)
                    exam_start=datetime.fromisoformat(priority['exam'])
                    if end<=exam_start:
                        sources=[e for e in source_work if e['subject']==code and source_phases.get(e['id'],'practice')==phase]
                        source=next((e for e in sources if e['start'][:10]==day.isoformat()),None)
                        if source is None:source=next((e for e in sources if e['start'][:10]>=day.isoformat()),sources[-1] if sources else None)
                        row=add(a,end,'study',code,title+' · '+name,'قبل الامتحان: '+priority['reason']+' · '+
                            ((source.get('target','') if source else '') or 'افتح الكتاب ثم طبّق وصحّح الخطأ وعلّم النقطة الضعيفة'),phase)
                        if row and source:row['pages']=source.get('pages','')
                        if row and focus:
                            row['title']=title+'، '+focus['title']
                            row['target']='قبل الامتحان: '+priority['reason']+'؛ '+(focus['topics'] or 'راجع أهداف الوحدة من الكتاب ثم حل أسئلتها')
                            row['pages']=focus['pages']
                    minutes-=chunk;slots[index][0]=end
                    if end>=b:index+=1
        # Optional weak-topic buffer, always before the next available subject exam.
        if candidates and index<len(slots):
            a,b=slots[index]
            if (b-a).total_seconds()>=900:add(a,a+timedelta(minutes=15),'reserve','R','احتياط للنقاط الضعيفة')
    return store.validate(draft)


def buffer_events(data,keep_breaks=True):
    """Fixed prayer/travel/recovery windows for AI, split around existing fixed events."""
    cfg=settings(data)
    fixed=[e for e in data['events'] if e['kind']=='exam' or keep_breaks and e['kind']=='break']
    busy=[(datetime.fromisoformat(e['start']),datetime.fromisoformat(e['end'])) for e in fixed]
    result=[]
    for info in all_days(data):
        windows=[(datetime.fromisoformat(p['start']),datetime.fromisoformat(p['end']),'صلاة '+p['name']) for p in info['prayers']['items']]
        for exam in info['exams']:
            start=datetime.fromisoformat(exam['start']);end=datetime.fromisoformat(exam['end'])
            windows.extend([(start-timedelta(minutes=cfg['exam_buffer']),start,'تجهيز ووصول للامتحان'),
                            (end,end+timedelta(minutes=cfg['recovery_minutes']),'تعافٍ بعد الامتحان')])
        for index,(a,b,title) in enumerate(windows):
            for serial,(left,right) in enumerate(list(subtract(a,b,busy))):
                identity='protected-'+__import__('uuid').uuid4().hex
                result.append(dict(id=identity,kind='break',subject=None,title=title,pages='',target='وقت محجوز في الخطة اليومية',
                                   start=left.isoformat(),end=right.isoformat()))
                busy.append((left,right))
    return result


def validate_study_constraints(data):
    cfg=settings(data)
    validate_prayer_conflicts(data)
    for info in all_days(data):
        regular=0;morning=0
        for row in data['events']:
            if row['kind']!='study' or row['start'][:10]!=info['date']:continue
            a=datetime.fromisoformat(row['start']);b=datetime.fromisoformat(row['end'])
            duration=int((b-a).total_seconds()/60)
            exam=next((x for x in info['exams'] if x['subject']==row['subject']),None)
            if exam and b<=datetime.fromisoformat(exam['start'])-timedelta(minutes=cfg['exam_buffer']):
                if a.hour<6:raise PlanError('المراجعة الصباحية تبدأ بعد 06:00')
                morning+=duration
            else:
                if info['rest']:raise PlanError('أُضيفت دراسة إلى يوم محدد للراحة')
                if a.strftime('%H:%M')<info['start'] or b.strftime('%H:%M')>info['end']:raise PlanError('الدراسة خارج الوقت المتاح لهذا اليوم')
                if info['exams'] and a<max(datetime.fromisoformat(e['end'])+timedelta(minutes=cfg['recovery_minutes']) for e in info['exams']):
                    raise PlanError('احجز وقت التعافي بعد الامتحان قبل دراسة المادة التالية')
                regular+=duration
        if morning>20:raise PlanError('المراجعة الصباحية يجب أن تبقى خفيفة، حتى 20 دقيقة')
        if regular>info['budget']:raise PlanError('المسودة تتجاوز مدة الدراسة المتاحة في '+info['date'])
