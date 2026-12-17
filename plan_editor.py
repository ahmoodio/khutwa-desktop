"""Manual plan editing and reviewable Gemini-generated timetable drafts."""
from copy import deepcopy
from datetime import datetime
import os
import threading
import gi
gi.require_version('Gtk','4.0');gi.require_version('Adw','1')
from gi.repository import Gtk,Adw,GLib
from dashboard import column,row,text,clear
from agenda_filter import normalize
from plan_store import PlanError,save_subject,remove_subject,save_event,archive_event,blank_plan
from gemini_planner import DEFAULT_MODEL,generate,draft_from_response
from api_secrets import secret_api,remember_key,recalled_key,forget_key


def entry(value='',placeholder=''):
    return Gtk.Entry(text=value,placeholder_text=placeholder,hexpand=True)


def field(parent,title,widget):
    parent.append(text(title,'small'));parent.append(widget)
    return widget


def action(parent,title,callback,css=None):
    button=Gtk.Button(label=title)
    if css:button.add_css_class(css)
    button.connect('clicked',callback);parent.append(button)
    return button


def scroll(widget):
    container=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,vexpand=True)
    container.set_child(widget);return container


def text_value(widget):
    buffer=widget.get_buffer()
    return buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),True)


class PlanEditor:
    def __init__(self,app):
        self.app=app;self.store=app.plan_store;self.draft=self.store.read()
        self.closed=False;self.ai_busy=False;self.candidate=None
        self.dialog=Adw.Dialog(title='تعديل الخطة وتوليد الجدول',content_width=900,content_height=760)
        self.dialog.add_css_class('brand-dialog')
        self.dialog.connect('closed',lambda *_:setattr(self,'closed',True))
        layout=column(0);layout.append(Adw.HeaderBar())
        controls=row(8);controls.set_margin_start(18);controls.set_margin_end(18)
        action(controls,'حفظ وتطبيق',self.save,'suggested-action')
        action(controls,'إلغاء',lambda *_:self.dialog.close())
        self.message=text('تغييراتك مسودة حتى تضغط حفظ. الإنجازات القديمة تبقى في السجل.','small')
        controls.append(self.message);layout.append(controls)
        self.stack=Gtk.Stack(vexpand=True)
        switcher=Gtk.StackSwitcher(stack=self.stack,halign=Gtk.Align.CENTER)
        switcher.add_css_class('resource-switcher');layout.append(switcher);layout.append(self.stack)
        settings=column(10,'page')
        self.title=field(settings,'عنوان الخطة',entry(self.draft['title']))
        self.caption=field(settings,'وصف اختياري، مثل الصف أو المدرسة',entry(self.draft.get('student_label','الصف الحادي عشر · السيب')))
        dates=row(10)
        self.first=field(dates,'البداية · YYYY-MM-DD',entry(self.draft['start_date']))
        self.last=field(dates,'النهاية · YYYY-MM-DD',entry(self.draft['end_date']))
        settings.append(dates)
        settings.append(text('المواعيد بتوقيت عُمان. يمكن تعديل الفترة والمواد والجلسات والامتحانات.','small'))
        action(settings,'بدء خطة فارغة مع حفظ السجل القديم',self.new_blank)
        self.stack.add_titled(scroll(settings),'settings','الخطة')
        subjects=column(10,'page')
        action(subjects,'إضافة مادة',lambda *_:self.edit_subject())
        self.subject_list=column(8);subjects.append(self.subject_list)
        self.stack.add_titled(scroll(subjects),'subjects','المواد')
        events=column(10,'page')
        action(events,'إضافة جلسة أو امتحان أو استراحة',lambda *_:self.edit_event())
        self.search=Gtk.SearchEntry(placeholder_text='ابحث باسم مادة أو درس أو تاريخ…')
        self.search.connect('search-changed',lambda *_:self.render_events());events.append(self.search)
        self.event_list=column(7);events.append(self.event_list)
        self.stack.add_titled(scroll(events),'events','الجدول')
        self.build_ai()
        self.dialog.set_child(layout)
        self.render_subjects();self.render_events()

    def present(self):self.dialog.present(self.app.window)

    def settings_into(self,data):
        data['title']=self.title.get_text().strip()
        data['student_label']=self.caption.get_text().strip()
        data['start_date']=self.first.get_text().strip();data['end_date']=self.last.get_text().strip()

    def new_blank(self,*_):
        blank_plan(self.draft)
        self.title.set_text(self.draft['title']);self.caption.set_text('')
        self.render_subjects();self.render_events()
        self.message.set_text('المسودة فارغة الآن؛ أضف موادك ومواعيدها. إلغاء يعيد الخطة السابقة.')

    def render_subjects(self):
        clear(self.subject_list)
        archived=column(7)
        for code,info in self.draft['subjects'].items():
            if code=='R':continue
            card=column(7,'surface-card');card.append(text(info['name'],'card-heading'))
            controls=row(6)
            if info.get('archived'):
                action(controls,'استعادة المادة',lambda _,c=code:self.restore_subject(c))
                card.append(controls);archived.append(card);continue
            card.append(text(('أولوية عالية' if info.get('priority')=='high' else 'أولوية قياسية')+
                             (' · رتبة الصعوبة '+str(info['hardness_rank']) if info.get('hardness_rank') else '')+
                             (' · كتابة فقط' if info.get('study_mode')=='writing_only' else ''),'small'))
            action(controls,'تعديل',lambda _,c=code:self.edit_subject(c))
            action(controls,'إزالة من الخطة',lambda _,c=code:self.delete_subject(c))
            card.append(controls);self.subject_list.append(card)
        if archived.get_first_child():
            expander=Gtk.Expander(label='مواد مؤرشفة · سجلاتها محفوظة')
            expander.set_child(archived);self.subject_list.append(expander)

    def restore_subject(self,code):
        self.draft['subjects'][code]['archived']=False
        self.render_subjects();self.render_events()

    def delete_subject(self,code):
        remove_subject(self.draft,code);self.render_subjects();self.render_events()
        self.message.set_text('أُزيلت المادة ومواعيدها من المسودة؛ السجل محفوظ. اضغط حفظ لتطبيق ذلك.')

    def child_dialog(self,title):
        dialog=Adw.Dialog(title=title,content_width=520,content_height=660)
        dialog.add_css_class('brand-dialog')
        outer=column(0);outer.append(Adw.HeaderBar());body=column(10,'page')
        error=text('','small')
        outer.append(scroll(body));outer.append(error)
        dialog.set_child(outer)
        return dialog,body,error

    def edit_subject(self,code=None):
        current=self.draft['subjects'].get(code,{})
        dialog,body,error=self.child_dialog('تعديل المادة' if code else 'إضافة مادة')
        name=field(body,'اسم المادة',entry(current.get('name','')))
        priority=field(body,'الأولوية',Gtk.DropDown.new_from_strings(['قياسية','عالية']))
        priority.set_selected(1 if current.get('priority')=='high' else 0)
        rank=field(body,'ترتيب الصعوبة · ١ هو الأصعب',Gtk.DropDown.new_from_strings(['غير محدد','١','٢','٣','٤','٥']))
        rank.set_selected(current.get('hardness_rank') or 0)
        writing=Gtk.CheckButton(label='كتابة فقط عند توليد جدول هذه المادة',active=current.get('study_mode')=='writing_only')
        body.append(writing)
        scope=Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        scope.get_buffer().set_text(current.get('scope',''))
        holder=Gtk.ScrolledWindow(min_content_height=90);holder.set_child(scope)
        field(body,'الدروس والصفحات أو نطاق المقرر (اختياري)',holder)
        def accept(*_):
            try:
                save_subject(self.draft,code,name=name.get_text(),priority=('standard','high')[priority.get_selected()],
                             rank=rank.get_selected() or None,scope=text_value(scope),writing_only=writing.get_active())
                self.render_subjects();self.render_events();dialog.close()
            except (PlanError,ValueError) as exc:error.set_text(str(exc))
        action(body,'حفظ في المسودة',accept,'suggested-action')
        dialog.present(self.dialog)

    def render_events(self):
        if not hasattr(self,'event_list'):return
        clear(self.event_list)
        query=normalize(self.search.get_text()).split()
        events=sorted(self.draft['events'],key=lambda e:e['start'])
        for event in events:
            info=self.draft['subjects'].get(event.get('subject'),{})
            caption=event['start'][:10]+' · '+event['start'][11:16]+'–'+event['end'][11:16]+' · '+info.get('name','')
            if not all(word in normalize(caption+' '+event['title']+' '+event.get('pages','')) for word in query):continue
            card=column(5,'surface-card');card.append(text(event['title'],'card-heading'));card.append(text(caption,'small'))
            controls=row(6)
            action(controls,'تعديل',lambda _,i=event['id']:self.edit_event(i))
            action(controls,'إزالة',lambda _,i=event['id']:self.delete_event(i))
            card.append(controls);self.event_list.append(card)
        if not self.event_list.get_first_child():self.event_list.append(text('لا توجد مواعيد مطابقة. أضف جلسة أو ولّد مسودة من Gemini.','empty-state'))

    def delete_event(self,event_id):
        archive_event(self.draft,event_id);self.render_events()

    def edit_event(self,event_id=None):
        old=next((e for e in self.draft['events'] if e['id']==event_id),{})
        dialog,body,error=self.child_dialog('تعديل الموعد' if old else 'إضافة موعد')
        kinds=('study','exam','break','reserve')
        kind=field(body,'نوع الموعد',Gtk.DropDown.new_from_strings(['مذاكرة','امتحان','استراحة أو صلاة','احتياط للمراجعة']))
        kind.set_selected(kinds.index(old.get('kind','study')))
        codes=[c for c,s in self.draft['subjects'].items() if c!='R' and not s.get('archived')]
        subject=field(body,'المادة',Gtk.DropDown.new_from_strings([self.draft['subjects'][c]['name'] for c in codes]))
        if old.get('subject') in codes:subject.set_selected(codes.index(old['subject']))
        day=field(body,'التاريخ · YYYY-MM-DD',entry(old.get('start',self.first.get_text())[:10]))
        times=row(8);start=field(times,'البداية · HH:MM',entry(old.get('start','0000-00-00T08:00')[11:16]))
        end=field(times,'النهاية · HH:MM',entry(old.get('end','0000-00-00T08:30')[11:16]));body.append(times)
        title=field(body,'العنوان',entry(old.get('title','')))
        phases=('book','practice','recall')
        phase=field(body,'نوع التدريب',Gtk.DropDown.new_from_strings(['قراءة وفهم','تطبيق أو كتابة','استرجاع']))
        previous=self.draft.get('tailoring',{}).get('phases',{}).get(event_id,'practice')
        phase.set_selected(phases.index(previous) if previous in phases else 1)
        pages=field(body,'الصفحات أو مرجع الكتاب (اختياري)',entry(old.get('pages','')))
        target=field(body,'المطلوب إنجازه (اختياري)',entry(old.get('target','')))
        review=Gtk.CheckButton(label='مراجعة إضافية خارج نسبة الخطة',active=old.get('review_only',False));body.append(review)
        def changed(*_):
            subject.set_sensitive(kinds[kind.get_selected()] in ('study','exam'))
            phase.set_sensitive(kinds[kind.get_selected()]=='study')
            review.set_sensitive(kinds[kind.get_selected()]=='study')
        kind.connect('notify::selected',changed);changed()
        def accept(*_):
            try:
                save_event(self.draft,event_id,kind=kinds[kind.get_selected()],subject=codes[subject.get_selected()] if codes else None,
                           day=day.get_text().strip(),start=start.get_text().strip(),end=end.get_text().strip(),title=title.get_text(),
                           phase=phases[phase.get_selected()],pages=pages.get_text(),target=target.get_text(),review_only=review.get_active())
                self.render_events();dialog.close()
            except (PlanError,ValueError,IndexError) as exc:error.set_text(str(exc))
        action(body,'حفظ في المسودة',accept,'suggested-action')
        dialog.present(self.dialog)

    def build_ai(self):
        page=column(10,'page')
        page.append(text('ولّد مسودة من Gemini ثم راجعها قبل حفظها. أضف موادك وامتحاناتها أولًا.','subtitle'))
        self.key=field(page,'Gemini API key',Gtk.PasswordEntry(show_peek_icon=True))
        self.key.set_text(getattr(self.app,'gemini_key','') or os.environ.get('GEMINI_API_KEY',''))
        controls=row(8)
        action(controls,'استرجاع من خزنة النظام',lambda *_:self.keyring('load'))
        action(controls,'نسيان المفتاح المحفوظ',lambda *_:self.keyring('forget'))
        page.append(controls)
        self.remember=Gtk.CheckButton(label='تذكر المفتاح في خزنة النظام فقط (اختياري)')
        self.remember.set_sensitive(secret_api() is not None);page.append(self.remember)
        self.model=field(page,'اسم النموذج · يمكن تغييره حسب حسابك',entry(getattr(self.app,'gemini_model',DEFAULT_MODEL)))
        page.append(Gtk.LinkButton(uri='https://aistudio.google.com/apikey',label='إنشاء أو إدارة مفتاح Gemini ↗'))
        self.instructions=Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.instructions.get_buffer().set_text('أعطِ الأولوية للامتحان الأقرب والمواد الأصعب. المتاح يوميًا 08:00–21:00، وبعد الامتحان 13:15. أضف راحة وصلاة واحتياطًا، وقراءة من الكتاب ثم تطبيقًا واسترجاعًا. المواد المخصصة للكتابة فقط تحتاج تدريبًا قصيرًا، دون قراءة أو قواعد منفصلة. لا تخترع صفحات من الكتاب.')
        area=Gtk.ScrolledWindow(min_content_height=140);area.set_child(self.instructions)
        field(page,'أوقاتك المتاحة وأيام الراحة وطريقتك والقيود المطلوبة',area)
        self.keep_breaks=Gtk.CheckButton(label='حافظ على الاستراحات والصلاة الموجودة؛ الامتحانات تبقى دائمًا ثابتة',active=True)
        page.append(self.keep_breaks)
        page.append(text('يُرسل إلى Gemini ما كتبته هنا مع المواد والامتحانات والفترة فقط. لا يُرسل سجل الإنجاز أو الملاحظات أو PDF أو بيانات المتصفح. الاستخدام يُحسب على حساب API الخاص بك.','small'))
        self.generate_button=action(page,'توليد مسودة',self.generate_ai,'suggested-action')
        self.spinner=Gtk.Spinner();page.append(self.spinner)
        self.ai_status=text('المفتاح في الذاكرة ما لم تختَر خزنة النظام؛ لا يُكتب في مجلد التطبيق أو ZIP.','small');page.append(self.ai_status)
        self.use_candidate=action(page,'استخدام هذه المسودة للمراجعة في الجدول',self.accept_ai)
        self.use_candidate.set_sensitive(False)
        self.preview=column(5);page.append(self.preview)
        self.stack.add_titled(scroll(page),'gemini','Gemini')

    def keyring(self,operation):
        self.ai_status.set_text('جارٍ الاتصال بخزنة النظام…')
        def done(key,message):
            if self.closed:return False
            if operation=='load' and key:self.key.set_text(key)
            self.ai_status.set_text(message)
            return False
        def work():
            try:
                key=recalled_key(self.store.root) if operation=='load' else ''
                if operation=='forget':forget_key(self.store.root)
                message='استُرجع المفتاح.' if key else 'لا يوجد مفتاح محفوظ.' if operation=='load' else 'أُزيل المفتاح من الخزنة.'
            except Exception:key='';message='تعذّر الوصول إلى الخزنة. يمكنك إدخال المفتاح للجلسة الحالية.'
            GLib.idle_add(done,key,message)
        threading.Thread(target=work,daemon=True).start()

    def generate_ai(self,*_):
        if self.ai_busy:return
        base=deepcopy(self.draft)
        try:
            self.settings_into(base)
            # Old study blocks may be the very reason for regeneration. Only
            # fixed exams/breaks must already fit the requested date range.
            probe=deepcopy(base)
            probe['events']=[e for e in probe['events'] if e['kind']=='exam' or self.keep_breaks.get_active() and e['kind']=='break']
            self.store.validate(probe)
        except (PlanError,ValueError) as exc:self.ai_status.set_text(str(exc));return
        key=self.key.get_text();model=self.model.get_text().strip().removeprefix('models/')
        instructions=text_value(self.instructions);keep=self.keep_breaks.get_active();remember=self.remember.get_active()
        self.app.gemini_key=key;self.app.gemini_model=model
        self.ai_busy=True;self.candidate=None;self.use_candidate.set_sensitive(False)
        self.generate_button.set_sensitive(False);self.spinner.start();clear(self.preview)
        for name in ('settings','subjects','events'):self.stack.get_child_by_name(name).set_sensitive(False)
        for widget in (self.key,self.model,self.instructions,self.keep_breaks,self.remember):widget.set_sensitive(False)
        self.ai_status.set_text('جارٍ توليد المسودة والتحقق من المواعيد…')
        def done(candidate,summary,message):
            if self.closed:return False
            self.ai_busy=False;self.generate_button.set_sensitive(True);self.spinner.stop()
            for name in ('settings','subjects','events'):self.stack.get_child_by_name(name).set_sensitive(True)
            for widget in (self.key,self.model,self.instructions,self.keep_breaks):widget.set_sensitive(True)
            self.remember.set_sensitive(secret_api() is not None)
            if candidate is None:self.ai_status.set_text(message);return False
            self.candidate=candidate;self.use_candidate.set_sensitive(True)
            self.ai_status.set_text(summary+(' · '+message if message else '')+' · راجع المسودة؛ لم تتغير خطتك المحفوظة.')
            for event in candidate['events']:
                subject=candidate['subjects'].get(event.get('subject'),{}).get('name','')
                self.preview.append(text(event['start'][:10]+' '+event['start'][11:16]+'–'+event['end'][11:16]+' · '+subject+' · '+event['title'],'small'))
            return False
        def work():
            try:
                result=generate(base,api_key=key,instructions=instructions,model=model,keep_breaks=keep)
                candidate=draft_from_response(base,result,self.store,keep)
                summary=str(result.get('summary','مسودة جاهزة.'));message=''
                if remember and not self.closed:
                    try:remember_key(self.store.root,key)
                    except Exception:message='تعذّر حفظ المفتاح في الخزنة؛ بقي في الذاكرة فقط.'
            except Exception as exc:
                candidate=None;summary=''
                message=str(exc).replace(key,'[مفتاح مخفي]') if key else str(exc)
            GLib.idle_add(done,candidate,summary,message)
        threading.Thread(target=work,daemon=True).start()

    def accept_ai(self,*_):
        if self.candidate is None:return
        self.draft=deepcopy(self.candidate)
        self.render_subjects();self.render_events();self.stack.set_visible_child_name('events')
        self.message.set_text('مسودة Gemini جاهزة للتعديل؛ اضغط حفظ وتطبيق عندما تنتهي من مراجعتها.')

    def save(self,*_):
        if self.ai_busy:self.message.set_text('انتظر انتهاء Gemini أو أغلق المحرر لإلغاء المسودة.');return
        window=self.app.window
        if window.resources_page.browser.downloads or not window.resources_page.import_button.get_sensitive():
            self.message.set_text('انتظر اكتمال تنزيل أو استيراد PDF قبل تطبيق تغييرات الخطة.');return
        data=deepcopy(self.draft);self.settings_into(data)
        try:
            self.store.save(data,self.app.schedule)
            self.dialog.close()
            GLib.idle_add(self.app.reload_plan)
        except (PlanError,OSError,ValueError) as exc:self.message.set_text(str(exc))
