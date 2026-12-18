"""Small, validated curriculum records shared by manual editing and Gemini import."""
from copy import deepcopy
import uuid


class CurriculumError(ValueError):pass


def clean_text(value,label,limit,*,required=False):
    if not isinstance(value,str):raise CurriculumError(label+' يجب أن يكون نصًا')
    value=value.strip()
    if required and not value:raise CurriculumError('اكتب '+label)
    if len(value)>limit:raise CurriculumError(label+' أطول من الحد المسموح')
    return value


def normalize_units(values,previous=()):
    if not isinstance(values,list) or len(values)>60:raise CurriculumError('أدخل حتى 60 وحدة لكل مادة')
    old={x['title'].strip().casefold():x for x in previous if isinstance(x,dict) and isinstance(x.get('title'),str)}
    result=[];titles=set();identities=set()
    for raw in values:
        if not isinstance(raw,dict):raise CurriculumError('بيانات الوحدة غير صالحة')
        title=clean_text(raw.get('title',''),'عنوان الوحدة',180,required=True)
        key=title.casefold()
        if key in titles:raise CurriculumError('يوجد عنوان وحدة مكرر: '+title)
        topics=raw.get('topics',[])
        if not isinstance(topics,list) or len(topics)>100:raise CurriculumError('أدخل حتى 100 درس في الوحدة')
        topics=[clean_text(t,'اسم الدرس',240,required=True) for t in topics]
        if len({t.casefold() for t in topics})!=len(topics):raise CurriculumError('توجد دروس مكررة في الوحدة: '+title)
        identity=raw.get('id') or old.get(key,{}).get('id') or 'unit-'+uuid.uuid4().hex
        if not isinstance(identity,str) or len(identity)>100 or not identity.strip() or identity in identities:
            raise CurriculumError('معرّف الوحدة غير صالح أو مكرر')
        identities.add(identity);titles.add(key)
        result.append(dict(id=identity,title=title,topics=topics,pages=clean_text(raw.get('pages',''),'مرجع الكتاب',200)))
    return result


def ensure_catalog(data):
    """Supply the requested archived Biology option without activating a course."""
    subjects=data.setdefault('subjects',{})
    aliases={'الأحياء','احياء','أحياء','علم الأحياء','biology','bio'}
    if 'BIO' not in subjects and not any(str(x.get('name','')).strip().casefold() in aliases for x in subjects.values()):
        subjects['BIO']=dict(name='الأحياء',priority='standard',hardness_rank=None,difficulty=None,
                             scope='',study_mode='full',units=[],archived=True)
    return data


def unit_focus(subject,first,exam_day,day):
    """Distribute provided units across the remaining pre-exam dates, without claiming completion."""
    units=subject.get('units',[])
    if not units:return None
    days=max(1,(exam_day-first).days);offset=max(0,min(days-1,(day-first).days))
    left=offset*len(units)//days;right=max(left+1,(offset+1)*len(units)//days)
    selected=units[left:right]
    return dict(title='، '.join(x['title'] for x in selected),
                topics='؛ '.join(t for x in selected for t in x.get('topics',[]))[:2400],
                pages='؛ '.join(x['pages'] for x in selected if x.get('pages'))[:1000])


def merge_unit_additions(previous,proposed):
    """AI import adds topics; deletion stays an explicit manual action."""
    incoming=normalize_units(proposed,previous)
    merged=deepcopy(previous);positions={x['title'].casefold():i for i,x in enumerate(merged)}
    for unit in incoming:
        index=positions.get(unit['title'].casefold())
        if index is None:
            positions[unit['title'].casefold()]=len(merged);merged.append(unit);continue
        old=merged[index];seen={x.casefold() for x in old.get('topics',[])}
        old['topics']=[*old.get('topics',[]),*(x for x in unit['topics'] if x.casefold() not in seen)]
        if unit['pages']:old['pages']=unit['pages']
    return normalize_units(merged)
