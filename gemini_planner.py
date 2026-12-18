"""Gemini timetable drafts using an API key supplied at runtime, never saved here."""
from copy import deepcopy
from datetime import date, datetime
from urllib.error import HTTPError,URLError
from urllib.request import Request,urlopen,build_opener,HTTPRedirectHandler,HTTPSHandler
import json
from portable_ssl import context as ssl_context
import re
from plan_store import PlanError,archive_event,save_event
from daily_planner import all_days,settings as planning_settings,validate_study_constraints,buffer_events

DEFAULT_MODEL='gemini-3.5-flash-lite'
ENDPOINT='https://generativelanguage.googleapis.com/v1beta/models/'


class GeminiError(ValueError):pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def generation_context(data,instructions,keep_breaks=True):
    if not instructions.strip():raise GeminiError('اكتب أوقاتك المتاحة وطريقة المذاكرة المطلوبة.')
    if not 0<=(date.fromisoformat(data['end_date'])-date.fromisoformat(data['start_date'])).days<=30:
        raise GeminiError('اختر فترة حتى ٣١ يومًا لتوليد مسودة واحدة.')
    subjects={code:{k:info.get(k) for k in ('name','priority','hardness_rank','scope','study_mode','units')}
              for code,info in data['subjects'].items() if code!='R' and not info.get('archived')}
    if not subjects:raise GeminiError('أضف موادك أولًا من تبويب المواد.')
    fixed=[{k:e.get(k) for k in ('kind','subject','title','start','end')}
           for e in data['events'] if e['kind']=='exam' or keep_breaks and e['kind']=='break']
    fixed.extend({k:e.get(k) for k in ('kind','subject','title','start','end')} for e in buffer_events(data,keep_breaks))
    return dict(title=data['title'],start_date=data['start_date'],end_date=data['end_date'],
                timezone=data['timezone'],subjects=subjects,fixed_events=fixed,instructions=instructions.strip(),
                planning=planning_settings(data),days=all_days(data))


def schema_for(codes):
    fields=dict(date={'type':'string','description':'YYYY-MM-DD'},start={'type':'string','description':'HH:MM'},
                end={'type':'string','description':'HH:MM'},kind={'type':'string','enum':['study','break','reserve']},
                subject={'type':'string','enum':list(codes)+['R','none']},title={'type':'string'},
                pages={'type':'string'},target={'type':'string'},phase={'type':'string','enum':['book','practice','recall','none']})
    return {'type':'object','properties':{'summary':{'type':'string'},'events':{'type':'array','items':{
        'type':'object','properties':fields,'required':list(fields)}}},'required':['summary','events']}


def generate(data,*,api_key,instructions,model=DEFAULT_MODEL,keep_breaks=True,opener=None):
    key=api_key.strip()
    if not key or '\n' in key or '\r' in key:raise GeminiError('أدخل مفتاح Gemini API صالحًا داخل التطبيق.')
    if not re.fullmatch(r'[A-Za-z0-9._-]+',model):raise GeminiError('اكتب اسم النموذج فقط، دون رابط أو مسار.')
    context=generation_context(data,instructions,keep_breaks)
    system=('Create a realistic Arabic study timetable draft using only the supplied subject IDs. '
            'Keep ALL fixed events untouched; do not repeat them in output. Never overlap any events. '
            'Use provided unit titles and topics as the study scope; do not invent a different syllabus. '
            'When no units are supplied, use the supplied scope and user instructions. '
            'Study sessions must finish before their subject exam starts. Respect availability, rest, prayer, '
            'priority and difficulty in the instructions. Use the supplied daily budget, availability, daily priorities and prayer windows. '
            'No study or reserve during prayer windows. Leave the specified travel buffer before exams and recovery after exams. '
            'On exam days only short familiar recall before travel; deeper study for later exams follows recovery. '
            'Weekend days have lighter budgets. Subjects whose exams are finished get no more study. Rank 1 is hardest. Include textbook concepts, '
            'practice and recall, except writing_only subjects: short writing practice only. '
            'Use reserve with subject R for optional weak-topic buffers, break with subject none. '
            'Use book/practice/recall phase for study, phase none otherwise. Do not invent textbook page numbers; '
            'leave pages empty unless provided. Do not claim completed work or guaranteed syllabus coverage. '
            'Return JSON only. No exams or new subjects. If constraints cannot be met, return no events '
            'and explain in the summary rather than fabricate a schedule.')
    generated=request_json(api_key=key,model=model,system=system,prompt=context,schema=schema_for(context['subjects']),opener=opener,max_tokens=32768)
    if not isinstance(generated.get('events'),list):raise GeminiError('إجابة Gemini لا تتضمن جلسات صالحة')
    if not generated['events']:raise GeminiError('تعذّر تكوين جدول بهذه الشروط. '+str(generated.get('summary',''))[:600])
    if len(generated['events'])>1500:raise GeminiError('عدد الجلسات كبير جدًا؛ قلّل فترة التوليد.')
    return generated


def request_json(*,api_key,model,system,prompt,schema,opener=None,max_tokens=16384):
    key=api_key.strip()
    if not key or '\n' in key or '\r' in key:raise GeminiError('أدخل مفتاح Gemini API صالحًا داخل التطبيق.')
    if not re.fullmatch(r'[A-Za-z0-9._-]+',model):raise GeminiError('اكتب اسم النموذج فقط، دون رابط أو مسار.')
    payload={'systemInstruction':{'parts':[{'text':system}]},
             'contents':[{'role':'user','parts':[{'text':json.dumps(prompt,ensure_ascii=False)}]}],
             'generationConfig':{'responseMimeType':'application/json','responseJsonSchema':schema,'maxOutputTokens':max_tokens}}
    request=Request(ENDPOINT+model+':generateContent',data=json.dumps(payload,ensure_ascii=False).encode(),
                    headers={'Content-Type':'application/json','x-goog-api-key':key},method='POST')
    try:
        open_request=opener or build_opener(NoRedirect(),HTTPSHandler(context=ssl_context())).open
        with open_request(request,timeout=120) as response:
            raw=response.read(16*1024*1024+1)
            if len(raw)>16*1024*1024:raise GeminiError('إجابة Gemini كبيرة جدًا. قلّل الفترة أو عدد الجلسات.')
        result=json.loads(raw)
    except HTTPError as exc:
        exc.close()
        messages={400:'رفض Gemini صيغة الطلب أو إعداد النموذج.',401:'مفتاح Gemini غير صالح.',
                  403:'المفتاح لا يملك صلاحية استخدام النموذج.',404:'النموذج غير متاح؛ عدّل اسمه حسب حسابك.',
                  429:'حصة Gemini أو حد الطلبات لا يسمح الآن. حاول لاحقًا.',503:'خدمة Gemini غير متاحة مؤقتًا.'}
        raise GeminiError(messages.get(exc.code,'تعذّر الاتصال بـ Gemini؛ رمز HTTP '+str(exc.code))) from None
    except (URLError,TimeoutError,OSError):raise GeminiError('لم يكتمل الاتصال بـ Gemini. تحقق من الإنترنت وأعد المحاولة.') from None
    except (ValueError,UnicodeError):raise GeminiError('لم يُرجع Gemini إجابة JSON صالحة.') from None
    try:
        candidate=result['candidates'][0]
        if candidate.get('finishReason') not in (None,'STOP'):raise GeminiError('لم يكتمل التوليد؛ قلّل الطلب أو جرّب نموذجًا آخر')
        text=''.join(part.get('text','') for part in candidate['content']['parts'] if not part.get('thought'))
        generated=json.loads(text)
        if not isinstance(generated,dict):raise ValueError()
    except GeminiError:raise
    except (KeyError,IndexError,TypeError,ValueError):raise GeminiError('إجابة Gemini غير مكتملة أو محجوبة. عدّل التعليمات وأعد المحاولة.') from None
    return generated


def generate_subjects(data,*,api_key,instructions,model=DEFAULT_MODEL,opener=None):
    if not isinstance(instructions,str) or not instructions.strip():raise GeminiError('الصق فهرس الكتاب أو اكتب المواد والوحدات المطلوبة')
    if len(instructions)>30000:raise GeminiError('النص طويل جدًا؛ استورد حتى 20 مادة في كل مرة')
    unit={'type':'object','properties':{'title':{'type':'string'},'topics':{'type':'array','items':{'type':'string'}},'pages':{'type':'string'}},'required':['title','topics','pages']}
    subject={'type':'object','properties':{'name':{'type':'string'},'priority':{'type':'string','enum':['high','standard']},
        'hardness_rank':{'type':'integer','minimum':0,'maximum':5},'study_mode':{'type':'string','enum':['full','writing_only']},
        'scope':{'type':'string'},'units':{'type':'array','items':unit}},'required':['name','priority','hardness_rank','study_mode','scope','units']}
    schema={'type':'object','properties':{'summary':{'type':'string'},'subjects':{'type':'array','items':subject}},'required':['summary','subjects']}
    system=('Organize the user-provided subjects and syllabus into an Arabic curriculum proposal. '
        'Return 1 to 20 subjects with unit titles, individual topic names and only explicitly supplied textbook references. '
        'Reuse an existing subject name exactly when updating that same subject; never invent subject IDs or exam dates. '
        'Do not include completed work, marks, schedules, file paths or API keys. Rank 1 is hardest and 0 means unspecified. '
        'Default to standard priority and full study mode unless requested. Preserve writing_only when requested. '
        'Extract from the supplied text. Only suggest new unit outlines if the user explicitly asks for an outline; '
        'label such suggestions in the summary as proposals to verify against the textbook, never as an official syllabus. '
        'Never invent page numbers or claim completeness. If the input gives no usable subjects, return an empty subjects array and explain.')
    prompt=dict(instructions=instructions.strip(),existing_subjects=[dict(name=x['name'],archived=bool(x.get('archived'))) for c,x in data['subjects'].items() if c!='R'])
    result=request_json(api_key=api_key,model=model,system=system,prompt=prompt,schema=schema,opener=opener)
    if not isinstance(result.get('subjects'),list) or not 1<=len(result['subjects'])<=20:
        raise GeminiError('لم ينتج الاقتراح مواد صالحة. '+str(result.get('summary',''))[:600])
    return result


def draft_from_response(base,result,store,keep_breaks=True):
    draft=deepcopy(base)
    subjects={code for code,info in draft['subjects'].items() if code!='R' and not info.get('archived')}
    for event in list(draft['events']):
        if event['kind']!='exam' and not (keep_breaks and event['kind']=='break'):archive_event(draft,event['id'])
    draft['events'].extend(buffer_events(base,keep_breaks))
    for row in result['events']:
        try:
            kind=row['kind'];code=row['subject']
            if kind not in ('study','break','reserve'):raise PlanError('نوع جلسة غير مسموح من Gemini.')
            if kind=='study' and code not in subjects:raise PlanError('Gemini استخدم مادة غير موجودة.')
            if kind=='study' and base['subjects'][code].get('study_mode')=='writing_only' and row['phase']!='practice':
                raise PlanError('المسودة تضيف مذاكرة غير الكتابة لمادة مخصصة للكتابة فقط.')
            save_event(draft,kind=kind,subject=code,day=row['date'],start=row['start'],end=row['end'],
                       title=row['title'],pages=row.get('pages',''),target=row.get('target',''),phase=row.get('phase','practice'))
        except (KeyError,TypeError) as exc:raise PlanError('إحدى جلسات Gemini تفتقد بيانات مطلوبة.') from exc
    normalized=store.validate(draft)
    validate_study_constraints(normalized)
    return normalized
