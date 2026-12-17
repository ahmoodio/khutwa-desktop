"""Generate readable Arabic printouts from the same schedule used by the app."""
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
import cairo
import gi
gi.require_version('Pango','1.0')
gi.require_version('PangoCairo','1.0')
from gi.repository import Pango, PangoCairo
from core import Schedule, ar, date_text, clock_text, duration_text
from study_plan import subject_badges

ROOT=Path(__file__).resolve().parent
WIDTH,HEIGHT=595,842


class Printout:
    def __init__(self,path):
        self.surface=cairo.PDFSurface(str(path),WIDTH,HEIGHT)
        self.context=cairo.Context(self.surface)
        self.y=38
        self.page=1
        self.scale=1

    def line(self,value,size=10,bold=False,color=(.12,.22,.18),gap=5,limit=False):
        size *= self.scale
        gap *= self.scale
        layout=PangoCairo.create_layout(self.context)
        font=Pango.FontDescription(f'Noto Sans Arabic {"Bold" if bold else "Regular"}')
        font.set_absolute_size(size*Pango.SCALE)
        layout.set_font_description(font)
        layout.get_context().set_base_dir(Pango.Direction.RTL)
        layout.set_auto_dir(False)
        layout.set_text(value,-1)
        layout.set_width(int((WIDTH-76)*Pango.SCALE))
        layout.set_alignment(Pango.Alignment.RIGHT)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        if limit:
            layout.set_height(-1)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        _,height=layout.get_pixel_size()
        if self.y+height>HEIGHT-42:
            self.next_page()
        self.context.set_source_rgb(*color)
        self.context.move_to(38,self.y)
        PangoCairo.show_layout(self.context,layout)
        self.y += height+gap

    def next_page(self):
        self.context.show_page()
        self.y=38
        self.page+=1

    def finish(self):
        self.surface.finish()


def generate(source=None,output_dir=None):
    schedule=Schedule(Path(source) if source else ROOT/'schedule.json')
    output=Path(output_dir) if output_dir else ROOT/'assets'
    output.mkdir(parents=True,exist_ok=True)
    days=[schedule.start_date+timedelta(days=i) for i in range((schedule.end_date-schedule.start_date).days+1)]
    summary=Printout(output/'study-plan.pdf')
    summary.line('خُطوة · '+schedule.data['title'],19,True)
    summary.line(schedule.start_date.isoformat()+' – '+schedule.end_date.isoformat()+' · بتوقيت عُمان',11)
    summary.line('الكتاب أولًا ← تطبيق وأسئلة ← استرجاع بلا كتاب',12,True)
    ranked=sorted((v for k,v in schedule.subjects.items() if k!='R' and not v.get('archived') and v.get('hardness_rank')),key=lambda v:v['hardness_rank'])
    if ranked:summary.line('ترتيب الصعوبة: '+'، '.join(v['name'] for v in ranked)+' · الامتحان الأقرب أولًا.',10)
    for day in days:
        events=schedule.on(day)
        summary.y+=8
        summary.line(date_text(day)+' · '+ar(day.year),12,True)
        for exam in events:
            if exam.kind=='exam':
                summary.line('امتحان '+schedule.name(exam)+' · '+clock_text(exam.start)+'–'+clock_text(exam.end),10,True)
        totals=defaultdict(int)
        for event in events:
            if event.kind=='study' and not event.review_only: totals[event.subject]+=event.minutes
        summary.line(' · '.join(schedule.subjects[code]['name']+': '+ar(minutes)+' د' for code,minutes in totals.items()) or 'مراجعة صباحية خفيفة فقط',10)
        summary.line(schedule.data.get('day_notes',{}).get(day.isoformat(),''),9,color=(.3,.4,.34))
    summary.finish()

    daily=Printout(output/'study-plan-daily.pdf')
    daily.scale=.92
    for index,day in enumerate(days):
        if index: daily.next_page()
        daily.line('خُطوة · '+date_text(day)+' '+ar(day.year),17,True)
        daily.line(schedule.data.get('day_notes',{}).get(day.isoformat(),''),9)
        events=schedule.on(day)
        for event in events:
            if event.kind=='exam':
                daily.line('الامتحان: '+schedule.name(event)+' · '+clock_text(event.start)+'–'+clock_text(event.end),11,True)
        subjects=defaultdict(list)
        for event in events:
            if event.kind=='study': subjects[event.subject].append(event)
        for code,tasks in subjects.items():
            daily.y+=5
            daily.line(schedule.subjects[code]['name']+' · '+duration_text(sum(e.minutes for e in tasks)),11,True,gap=2)
            for event in tasks:
                daily.line('□ '+clock_text(event.start)+'–'+clock_text(event.end)+' · '+event.title+' · '+ar(event.minutes)+' د',9,gap=2)
            ref=next((e.pages for e in tasks if e.pages),'')
            if ref: daily.line('الكتاب: '+ref.replace('\n','؛ '),8,color=(.3,.4,.34),limit=True,gap=2)
        for event in events:
            if event.kind=='reserve':
                daily.line('□ احتياط إعادة القراءة: '+clock_text(event.start)+'–'+clock_text(event.end)+' · '+duration_text(event.minutes)+'، أو راحة عند عدم الحاجة',9)
        daily.line('فواصل الصلاة والراحة ظاهرة في التطبيق. أذان المسجد وإقامته هما المرجع.',8,color=(.3,.4,.34))
        daily.line('اختم كل مادة باسترجاع من الذاكرة. علّم الموضع الضعيف في التطبيق ليُحجز له احتياط قبل امتحانه.',8,color=(.3,.4,.34))
    daily.finish()
    print('Updated summary and daily checklist PDFs')


if __name__=='__main__': generate()
