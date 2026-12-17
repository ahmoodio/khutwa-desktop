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
    subjects={code:{k:info.get(k) for k in ('name','priority','hardness_rank','scope','study_mode')}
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
    payload={'systemInstruction':{'parts':[{'text':system}]},
             'contents':[{'role':'user','parts':[{'text':json.dumps(context,ensure_ascii=False)}]}],
             'generationConfig':{'responseMimeType':'application/json','responseJsonSchema':schema_for(context['subjects']),
                                 'maxOutputTokens':32768}}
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
        if candidate.get('finishReason') not in (None,'STOP'):raise GeminiError('لم يكتمل توليد المسودة. قلّل الفترة أو جرّب نموذجًا آخر.')
        text=''.join(part.get('text','') for part in candidate['content']['parts'] if not part.get('thought'))
        generated=json.loads(text)
        if not isinstance(generated,dict) or not isinstance(generated.get('events'),list):raise ValueError()
        if not generated['events']:raise GeminiError('تعذّر تكوين جدول بهذه الشروط. '+str(generated.get('summary',''))[:600])
        if len(generated['events'])>1500:raise GeminiError('عدد الجلسات كبير جدًا؛ قلّل فترة التوليد.')
    except GeminiError:raise
    except (KeyError,IndexError,TypeError,ValueError):raise GeminiError('إجابة Gemini غير مكتملة أو محجوبة. عدّل التعليمات وأعد المحاولة.') from None
    return generated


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
