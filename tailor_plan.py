"""Rebuild the Dec 17–30 blueprint from the preserved pre-tailoring schedule."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
import json
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ZONE = ZoneInfo("Asia/Muscat")
BLUEPRINT = {
    17: [("M",120),("C",80),("P",80),("W",35),("A",40)],
    18: [("M",120),("C",80),("P",80),("W",40),("A",45)],
    19: [("M",140),("C",80),("P",70),("E",20),("A",40)],
    20: [("E",20),("C",130),("P",80),("W",50),("A",50)],
    21: [("C",130),("P",80),("W",40),("A",80)],
    22: [("I",100),("P",90),("A",100),("W",40)],
    23: [("A",160),("P",80),("W",70)],
    24: [("P",150),("W",120)],
    25: [("P",120),("W",90)],
    26: [("P",140),("W",120)],
    27: [("W",190),("T",20)],
    28: [],
    29: [("T",20)],
    30: [],
}
RANKS = {"W":1, "A":2, "P":3, "M":4, "C":5}
STAGES = (
    ("book", "قراءة وفهم من الكتاب", "افتح الكتاب الورقي، راجع المفاهيم والأمثلة، واكتب ملخصًا قصيرًا بخط يدك."),
    ("practice", "تطبيق وأسئلة", "أغلق الملخص، حل أسئلة الكتاب أو نموذجًا سابقًا، ثم صحّح الأخطاء ودوّن سبب كل خطأ."),
    ("recall", "استرجاع سريع", "أغلق الكتاب: اشرح ثلاث أفكار أو قوانين من الذاكرة، وأجب عن سؤالين. علّم الموضع الضعيف لإعادة قراءته."),
)


def stamp(day, hour, minute=0):
    return datetime(2026,12,day,hour,minute,tzinfo=ZONE)


def build():
    data = json.loads((ROOT/'plan-history/schedule-before-tailoring.json').read_text())
    old_events = data['events']
    exams = [e for e in old_events if e['kind']=='exam']
    archived = {e['id']:e for e in data.get('archived_events',[])}
    for event in old_events:
        if event['kind'] != 'exam':
            archived[event['id']] = event
    # Keep IT history correctly labelled; it is not Elective English credit.
    data['subjects']['LEGACY_IT'] = dict(name='تقنية المعلومات (أرشيف)', difficulty=2,
                                        scope='محتوى الجدول السابق', archived=True)
    for event in archived.values():
        if event.get('subject') == 'T':
            event['subject'] = 'LEGACY_IT'
    for code, subject in data['subjects'].items():
        subject['priority'] = 'high' if code in RANKS else 'standard'
        subject['hardness_rank'] = RANKS.get(code)
    for code in ('E','T'):
        data['subjects'][code].update(difficulty=1,study_mode='writing_only',
            scope='تدريب كتابة قصير فقط؛ لا توجد حصص مستقلة للقراءة أو المفردات أو القواعد.')
    data['subjects']['W']['difficulty'] = 5
    data['subjects']['A']['difficulty'] = 4
    topics = defaultdict(list)
    for event in old_events:
        if (event['kind']=='study' and event.get('subject') not in ('T','R')
                and event['id'] not in data.get('retired_work_ids',[])):
            ref = event['title'] + (' · '+event['pages'] if event['pages'] else '')
            if ref not in topics[event['subject']]: topics[event['subject']].append(ref)
    topics['T'] = ['قراءة وفهم النصوص', 'مفردات في السياق', 'قواعد من وحداتك المقررة', 'كتابة وتحرير إجابة']
    counts = defaultdict(int)
    for blocks in BLUEPRINT.values():
        for code,_ in blocks: counts[code] += 1
    indices = defaultdict(int)
    events = list(exams)
    phases = {}

    def add(day, start, minutes, kind, code, title, target, suffix, pages='', review=False):
        prefix='writing-v7' if kind=='study' else 'tailor'
        event = dict(id=f'{prefix}-{day:02d}-{suffix}',kind=kind,subject=code,title=title,
                     pages=pages,target=target,start=start.isoformat(),
                     end=(start+timedelta(minutes=minutes)).isoformat(),review_only=review)
        events.append(event)
        return event

    for day, blocks in BLUEPRINT.items():
        exam = next((e for e in exams if e['start'][:10] == f'2026-12-{day:02d}'),None)
        if exam:
            exam_at = datetime.fromisoformat(exam['start'])
            writing=exam['subject'] in ('E','T')
            add(day,exam_at-timedelta(minutes=60 if writing else 75),5 if writing else 20,'study',exam['subject'],
                'فحص كتابة خفيف قبل الامتحان' if writing else 'مراجعة صباحية خفيفة قبل الامتحان',
                'راجع ترتيب الأفكار وبداية وخاتمة نموذجك، ثم افحص علامات الترقيم. لا تبدأ موضوعًا جديدًا.' if writing else
                '٥ د: بطاقة المفاهيم من الكتاب؛ ١٠ د: سؤالان مألوفان؛ ٥ د: استرجاع من الذاكرة. تجنّب بدء درس جديد.',
                'morning',review=True)
            add(day,exam_at-timedelta(minutes=55),10,'break',None,'تجهيز وهدوء قبل الامتحان',
                'الأدوات والماء ووقت كافٍ للوصول؛ ينتهي هذا الفاصل قبل الامتحان بـ٤٥ دقيقة.','exam-buffer')
            if day != 30:
                end = datetime.fromisoformat(exam['end'])
                add(day,end,int((stamp(day,13,15)-end).total_seconds()//60),'break',None,
                    'تعافٍ بعد الامتحان وغداء وصلاة', 'راحة قبل بدء مواد اليوم؛ لا تراجع إجابات الامتحان طويلًا.','recovery')
        if day == 30:
            add(day,stamp(day,9,20),20,'reserve','R','احتياط لإعادة القراءة',
                'تُجدول هنا تلقائيًا نقطة ضعيفة من مهارات الإنجليزية إذا وُجدت.','buffer')
            continue
        begin = stamp(day,13,15) if exam else stamp(day,9) if day in (25,26) else stamp(day,8)
        windows = [(stamp(day,12),stamp(day,13,15)),(stamp(day,15),stamp(day,15,30)),
                   (stamp(day,17,20),stamp(day,17,50)),(stamp(day,18,35),stamp(day,19,5))]
        if day in (18,25): windows[0] = (stamp(day,11),stamp(day,13,15))
        # Fixed prayer/lunch breaks, limited to the actual study portion below.
        cursor = begin
        serial = 0

        def place(minutes, code, title, target, stage, ref=''):
            nonlocal cursor, serial
            remaining = minutes
            while remaining:
                for left,right in windows:
                    if left <= cursor < right: cursor = right
                boundary = next((left for left,_ in windows if left > cursor),stamp(day,21))
                room = int((boundary-cursor).total_seconds()//60)
                chunk = min(50,remaining,room)
                if chunk <= 0: raise ValueError(f'Day {day} overflows')
                serial += 1
                suffix = f'{code}-{serial:02d}'
                event = add(day,cursor,chunk,'study',code,title,target,suffix,ref)
                phases[event['id']] = stage
                remaining -= chunk
                cursor += timedelta(minutes=chunk)
                if chunk == 50 and cursor+timedelta(minutes=5) <= boundary:
                    add(day,cursor,5,'break',None,'استراحة قصيرة وحركة','ابتعد عن الكتاب وخذ ماءً.',f'short-{serial:02d}')
                    cursor += timedelta(minutes=5)

        for code,minutes in blocks:
            if code in ('E','T'):
                for left,right in windows:
                    if left <= cursor < right or cursor < left < cursor+timedelta(minutes=minutes):
                        cursor=right
                place(minutes,code,'كتابة قصيرة وتصحيح',
                      '٣ د: خطّط لإجابتك؛ ١٢ د: اكتب إجابة لسؤال من الكتاب أو امتحان سابق؛ ٥ د: راجع التنظيم والوضوح والإملاء والترقيم.',
                      'practice','سؤال كتابة من كتابك أو ورقة سابقة؛ دون واجبات قراءة أو مفردات أو قواعد مستقلة.')
                continue
            i = indices[code]; indices[code] += 1
            pool = topics[code]
            # Spread all known textbook references across the subject's days.
            first = i*len(pool)//counts[code]; last = (i+1)*len(pool)//counts[code]
            refs = pool[first:last] or (pool[min(first,len(pool)-1):min(first,len(pool)-1)+1] if pool else [])
            ref = '\n'.join(refs) if refs else 'كتابك الورقي: حدّد الدروس والصفحات المقررة.'
            concept = max(5,round(minutes*.35/5)*5)
            recall = max(5,round(minutes*.15/5)*5)
            practice = minutes-concept-recall
            for (stage,title,target),amount in zip(STAGES,(concept,practice,recall)):
                if code == 'M' and day == 19:
                    title = {'book':'تثبيت القوانين وطرق الحل', 'practice':'اختبار رياضيات تجريبي وتصحيح', 'recall':'استرجاع القوانين قبل الامتحان'}[stage]
                elif code == 'P' and day in (25,26):
                    title = ('مسائل فيزياء عميقة وتصحيح' if day == 25 else 'نموذج فيزياء موقوت وتصحيح') if stage == 'practice' else title
                elif code == 'W' and day == 26 and stage == 'book':
                    title = 'مسح شامل للكتاب والملخصات'
                elif code == 'W' and day == 25 and stage == 'book':
                    title = 'إعادة قراءة أصعب موضوعات هذا وطني'
                elif code == 'A' and day == 23 and stage == 'practice':
                    title = 'تطبيق عربي نهائي وتصحيح الأخطاء'
                place(amount,code,title,target,stage,ref)
        for left,right in windows:
            if left >= begin and left < cursor:
                add(day,left,int((right-left).total_seconds()//60),'break',None,
                    'صلاة وراحة' if left.hour != 12 and not (day in (18,25) and left.hour==11) else 'صلاة وغداء وراحة',
                    'يُراعى أذان المسجد وإقامته.',f'prayer-{left.hour}')
        # One protected, finite slot per day; never consume another subject's block.
        for left,right in windows:
            if left <= cursor < right: cursor=right
            if cursor < left < cursor+timedelta(minutes=20): cursor=right
        if cursor+timedelta(minutes=20)>stamp(day,21): raise ValueError(f'No buffer on {day}')
        add(day,cursor,20,'reserve','R','احتياط لإعادة القراءة',
            'تُجدول النقاط الضعيفة تلقائيًا هنا حسب قرب الامتحان ثم ترتيب الصعوبة؛ راحة إذا لم توجد نقطة ضعيفة.','buffer')
    # Reuse an existing task identity only when its content and duration match.
    # Changed or removed tasks remain addressable for saved notes and completions.
    previous=json.loads((ROOT/'plan-history/schedule-before-writing-only.json').read_text())
    candidates=defaultdict(list)
    def identity(event):
        duration=datetime.fromisoformat(event['end'])-datetime.fromisoformat(event['start'])
        return (event['start'][:10],event.get('subject'),event['title'],event['pages'],event['target'],duration,event.get('review_only',False))
    for event in previous['events']:
        if event['kind']=='study': candidates[identity(event)].append(event['id'])
    for event in events:
        if event['kind']=='study' and candidates[identity(event)]:
            original=event['id'];event['id']=candidates[identity(event)].pop(0)
            if original in phases: phases[event['id']]=phases.pop(original)
    active_ids={e['id'] for e in events}
    for event in previous['events']:
        if event['kind']=='study' and event['id'] not in active_ids:
            archived[event['id']]=event
    data['events'] = sorted(events,key=lambda e:e['start'])
    data['archived_events'] = list(archived.values())
    data['retired_work_ids'] = sorted(e['id'] for e in archived.values() if e['kind'] in ('study','reserve'))
    data['legacy_progress_catalog'] = data.get('progress_catalog',[])
    data['progress_catalog'] = [dict(event_id=e['id'],weight=(datetime.fromisoformat(e['end'])-datetime.fromisoformat(e['start'])).total_seconds()/60,components=[])
                               for e in events if e['kind']=='study' and not e.get('review_only')]
    data['start_date']='2026-12-17'; data['end_date']='2026-12-30'
    data['historical_day_tasks']={}
    data['history_study_days'] = sorted(set(data.get('history_study_days',[])) | {e['start'][:10] for e in archived.values() if e['kind']=='study'})
    data['revision']=7
    data['tailoring'] = dict(effective_date='2026-12-17',weekend_days=['2026-12-25','2026-12-26'],
                            phases=phases,blueprint={str(d):dict(blocks) for d,blocks in BLUEPRINT.items()},
                            provisional_subjects=[],progress_basis='current_plan',writing_only_subjects=['E','T'],
                            morning_review_minutes=20,english_morning_review_minutes=5,weak_review_minutes=20)
    data['title']='خطة المذاكرة المخصصة · ١٧–٣٠ ديسمبر ٢٠٢٦'
    data['plan_notice']='الكتاب أولًا ← تطبيق ← استرجاع. أولوية الامتحان الأقرب؛ ترتيب الصعوبة: هذا وطني، العربي، الفيزياء، الرياضيات، الكيمياء.'
    data['notes']=['المذاكرة من الكتاب الورقي مع تطبيق واسترجاع؛ لا تُسجّل جلسة مكتملة تلقائيًا.',
                   'يومَا ٢٥ و٢٦ إجازة امتحانات: دراسة أقصر مع فيزياء وهذا وطني وراحة، وليسا يومين بلا مذاكرة.',
                   'نسبة الخطة الحالية لقائمة ١٧–٢٩ ديسمبر؛ الإنجازات القديمة محفوظة بالأرشيف ولا تمنح إنجازات جديدة.',
                   'الإنجليزية ومهارات الإنجليزية: تدريب كتابة فقط، جلستان قصيرتان لكل مادة؛ خمس دقائق لفحص الكتابة صباح الامتحان.',
                   'فواصل الصلاة تقديرية؛ أذان المسجد وإقامته هما المرجع.']
    data['day_notes']={f'2026-12-{d:02d}': ('إجازة نهاية الأسبوع وتعافٍ · دراسة أخف مع فيزياء وهذا وطني.' if d in (25,26) else
                       'راحة بعد الامتحان، ثم مواد اليوم التالية.' if any(e['start'][:10]==f'2026-12-{d:02d}' for e in exams) and d!=30 else
                       'فحص كتابة خفيف لخمس دقائق؛ امتحان مهارات الإنجليزية ١١:٠٠–١٣:٣٠.' if d==30 else
                       'الامتحان الأقرب أولًا، مع دعم يومي للمواد ذات الأولوية العالية.') for d in BLUEPRINT}
    for code,deadline in data['completion_deadlines'].items():
        work=[e for e in events if e.get('subject')==code and e['kind']=='study']
        if work: deadline['last_study']=max(e['end'] for e in work)
    data['day_notes']['2026-12-28']='امتحان هذا وطني صباحًا؛ راحة بعد الامتحان دون واجب إنجليزي.'
    data['day_notes']['2026-12-29']='تدريب كتابة واحد لمدة ٢٠ دقيقة لمهارات الإنجليزية، ثم وقت حر.'
    data['planning_summary']={'remaining_subject_minutes':dict((c,sum(m for blocks in BLUEPRINT.values() for code,m in blocks if code==c)) for c in counts),
                              'estimated':True,'as_of':'2026-12-17T08:00:00+04:00'}
    for key in ('source_allocations','merged_tasks','day_subjects'):
        data.pop(key,None)
    (ROOT/'schedule.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print('Built',len(events),'events;',len(data['progress_catalog']),'checklist tasks')


if __name__=='__main__': build()
