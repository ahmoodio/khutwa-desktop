"""Native Zawity access, PDF import, subject filtering and practice actions."""
import threading
from datetime import datetime
from pathlib import Path
import gi
gi.require_version('Gtk','4.0')
gi.require_version('Adw','1')
from gi.repository import Adw, Gtk, Gio, GLib
from dashboard import column, row, text, clear
from agenda_filter import normalize
from exam_resources import ARCHIVE_URL, ARCHIVE_YEAR, ARCHIVE_TERM, KINDS, ResourceLibrary, practice_task
from archive_fetch import ArchiveClient, FetchError
from embedded_browser import EmbeddedArchive


class ResourcesPage(Gtk.Box):
    def __init__(self,window,browser=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=0,vexpand=True)
        self.window = window
        self.closed=False
        all_subjects={k:v for k,v in window.schedule.subjects.items() if k!='R'}
        self.library = ResourceLibrary(window.state.path.parent/'exam-resources',all_subjects)
        try:used={r['subject'] for r in self.library.records()}
        except OSError:used=set()
        self.subjects = {k:{**v,'name':v['name']+(' (أرشيف)' if v.get('archived') else '')}
                         for k,v in all_subjects.items() if not v.get('archived') or k in used}
        self.codes = [None]+list(self.subjects)
        self.archive = ArchiveClient(self.library.root/'archive-cache')
        self.archive_busy = False
        self.archive_attempted = False
        self.archive_url = ARCHIVE_URL
        self.content=Gtk.Stack(vexpand=True,transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.browser=browser or EmbeddedArchive(window,self.library.root/'browser',self.browser_pdf)
        self.browser.window=window;self.browser.on_pdf=self.browser_pdf
        self.content.add_titled(self.browser,'website','الموقع')
        switcher=Gtk.StackSwitcher(stack=self.content,halign=Gtk.Align.CENTER)
        switcher.add_css_class('resource-switcher')
        self.append(switcher);self.append(self.content)
        self.page = column(14,'page')
        self.page.append(text('ملفاتي · نماذج وتدريب','brand'))
        self.page.append(text('ملفات PDF المحفوظة للتدريب، مرتبة حسب المادة.','subtitle'))
        official = column(9,'surface-card')
        official.append(text('أرشيف وزارة التعليم','card-heading'))
        official.append(text(ARCHIVE_YEAR+' · '+ARCHIVE_TERM,'muted small'))
        official.append(text('يفتح الرابط الذي أرسلته بمرشحاته الأصلية. هذه سنة أوراق سابقة، وليست سنة جدول امتحاناتك الحالي.','small'))
        link = Gtk.Button(label='فتح الأرشيف الرسمي ↗')
        link.add_css_class('suggested-action')
        link.connect('clicked',lambda *_:self.launch(ARCHIVE_URL))
        self.fetch_button = Gtk.Button(label='جلب الصفحة وتحديثها')
        self.fetch_button.add_css_class('suggested-action')
        self.fetch_button.connect('clicked',lambda *_:self.fetch_archive(self.archive_url))
        official.append(self.fetch_button)
        link.remove_css_class('suggested-action')
        official.append(link)
        self.archive_home = Gtk.Button(label='العودة إلى صفحة الأرشيف الأصلية')
        self.archive_home.connect('clicked',lambda *_:self.fetch_archive(ARCHIVE_URL))
        self.archive_home.set_visible(False)
        official.append(self.archive_home)
        self.archive_spinner = Gtk.Spinner()
        self.archive_spinner.set_visible(False)
        official.append(self.archive_spinner)
        self.archive_status = text('ستُجلب الصفحة عند فتح زاويتي.','small')
        official.append(self.archive_status)
        self.archive_results = column(8)
        official.append(self.archive_results)
        reader_page=column(12,'page');reader_page.append(official)
        reader_clamp=Adw.Clamp(maximum_size=1000,tightening_threshold=750);reader_clamp.set_child(reader_page)
        reader_scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,vexpand=True)
        reader_scroll.set_child(reader_clamp)
        self.content.add_titled(reader_scroll,'reader','النص والروابط')
        tools = column(9,'agenda-tools')
        self.search = Gtk.SearchEntry(placeholder_text='ابحث في ملفاتك…')
        self.search.connect('search-changed',lambda *_:self.render())
        tools.append(self.search)
        filters = row(8)
        self.subject = Gtk.DropDown.new_from_strings(['كل المواد']+[v['name'] for v in self.subjects.values()])
        self.subject.set_hexpand(True)
        self.subject.set_tooltip_text('تصفية ملفات المكتبة حسب المادة')
        self.subject.connect('notify::selected',lambda *_:self.render())
        self.kind = Gtk.DropDown.new_from_strings(['أسئلة وإجابات','أسئلة فقط','نماذج الإجابة'])
        self.kind.set_tooltip_text('نوع الملف')
        self.kind.connect('notify::selected',lambda *_:self.render())
        filters.append(self.subject);filters.append(self.kind)
        tools.append(filters)
        self.import_button = Gtk.Button(label='إضافة PDF من الجهاز')
        self.import_button.connect('clicked',self.choose_file)
        tools.append(self.import_button)
        self.page.append(tools)
        self.count = text('','muted small')
        self.page.append(self.count)
        self.list = column(10)
        self.page.append(self.list)
        self.page.append(text('ملفاتك المضافة محلية؛ لا تُرفع إلى الموقع. علامة «تدرّبت عليه» تخص الملف؛ إنجاز جلسة الخطة يحتاج تأكيدًا من المؤقت.','footer-note'))
        clamp=Adw.Clamp(maximum_size=1000,tightening_threshold=750)
        clamp.set_child(self.page)
        library_scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,vexpand=True)
        library_scroll.set_child(clamp)
        self.content.add_titled(library_scroll,'library','ملفاتي')
        self.content.connect('notify::visible-child-name',lambda *_:self.ensure_loaded())
        self.render()
        cached=self.archive.cached()
        if cached:
            self.render_archive(cached)
            self.archive_status.set_text('نسخة محفوظة · آخر جلب: '+self.fetch_time(cached))

    def show_subject(self,code=None):
        self.subject.set_selected(self.codes.index(code) if code in self.codes else 0)
        self.search.set_text('');self.kind.set_selected(0)
        self.content.set_visible_child_name('library' if code else 'website')
        self.window.views.set_visible_child_name('resources')
        self.render()
        self.ensure_loaded()

    def ensure_loaded(self):
        if self.closed:return
        if self.content.get_visible_child_name()=='website':
            self.browser.ensure_loaded()
        elif self.content.get_visible_child_name()=='reader' and not self.archive_attempted:
            self.fetch_archive(ARCHIVE_URL)

    def browser_pdf(self,path,name,url):
        self.import_details(path,name,downloaded_from=url,cleanup=True)

    def fetch_time(self,data):
        try:return datetime.fromisoformat(data['fetched_at']).astimezone(self.window.schedule.zone).strftime('%d/%m/%Y %H:%M')
        except ValueError:return 'وقت غير معروف'

    def fetch_archive(self,url):
        if self.archive_busy:return
        self.archive_attempted=True;self.archive_busy=True
        self.fetch_button.set_sensitive(False)
        self.archive_spinner.set_visible(True);self.archive_spinner.start()
        self.archive_status.set_text('جارٍ جلب الصفحة من الموقع…')
        def finished(data,message):
            if self.closed:return False
            self.archive_busy=False;self.fetch_button.set_sensitive(True)
            self.archive_spinner.stop();self.archive_spinner.set_visible(False)
            if data:
                self.render_archive(data)
                self.archive_status.set_text('جُلبت الصفحة · '+str(len(data['links']))+' رابط · '+self.fetch_time(data))
            else:
                cached=self.archive.cached(url)
                if cached:self.render_archive(cached)
                self.archive_status.set_text(message+(' · تُعرض النسخة المحفوظة، وليست تحديثًا مباشرًا.' if cached else ' · يمكنك إعادة المحاولة أو فتح المتصفح.'))
            return False
        def work():
            try:data=self.archive.fetch(url);message=''
            except (FetchError,OSError,ValueError) as exc:data=None;message=str(exc)
            GLib.idle_add(finished,data,message)
        threading.Thread(target=work,daemon=True).start()

    def render_archive(self,data):
        self.archive_url=data['requested_url']
        self.archive_home.set_visible(self.archive_url!=ARCHIVE_URL)
        clear(self.archive_results)
        self.archive_results.append(text(data['title'],'card-heading'))
        documents=[link for link in data['links'] if link.get('download_hint')]
        other=[link for link in data['links'] if not link.get('download_hint')]
        if not documents:
            self.archive_results.append(text('لم تُكتشف روابط تحميل واضحة. اعرض نص الصفحة أو اجلب رابطًا من الروابط الأخرى؛ قد يستخدم الموقع صفحات وسيطة أو JavaScript.','small'))
        for link in documents:
            self.archive_results.append(self.remote_link(link))
        if other:
            expander=Gtk.Expander(label='روابط أخرى في الصفحة ('+str(len(other))+')')
            links=column(8)
            for link in other:links.append(self.remote_link(link))
            scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,propagate_natural_height=True,max_content_height=300)
            scroll.set_child(links);expander.set_child(scroll)
            self.archive_results.append(expander)
        expander=Gtk.Expander(label='نص الصفحة المجلوبة')
        content=text(data['text'] or 'لا يوجد نص ظاهر.','small')
        content.set_selectable(True)
        scroll=Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,propagate_natural_height=True,max_content_height=260)
        scroll.set_child(content);expander.set_child(scroll)
        self.archive_results.append(expander)

    def remote_link(self,link):
        card=column(5,'selected-session')
        card.append(text(link['title'],'card-heading'))
        if link.get('context') and link['context']!=link['title']:
            card.append(text(link['context'],'small'))
        actions=row(8)
        if link.get('download_hint'):
            download=Gtk.Button(label='تنزيل PDF إلى المكتبة')
            download.connect('clicked',lambda *_:self.import_details(link['url'],link['title'],remote=True))
            actions.append(download)
        if not link.get('is_pdf'):
            inspect=Gtk.Button(label='جلب الرابط')
            inspect.connect('clicked',lambda *_:self.fetch_archive(link['url']))
            actions.append(inspect)
        browser=Gtk.Button(label='فتح ↗')
        browser.connect('clicked',lambda *_:self.launch(link['url']))
        actions.append(browser)
        card.append(actions)
        return card

    def launch(self,uri):
        try:
            Gio.AppInfo.launch_default_for_uri(uri,None)
            return True
        except GLib.Error as exc:
            self.window.toast('تعذّر فتح الرابط أو الملف: '+str(exc))
            return False

    def render(self):
        if not hasattr(self,'list'):return
        clear(self.list)
        try: records=self.library.records()
        except OSError as exc:
            self.count.set_text('تعذّر قراءة المكتبة: '+str(exc));return
        subject=self.codes[self.subject.get_selected()]
        kind=(None,'paper','answers')[self.kind.get_selected()]
        query=normalize(self.search.get_text()).split()
        records=[r for r in records if (not subject or r['subject']==subject) and (not kind or r['kind']==kind)
                 and all(word in normalize(r['title']+' '+r['year']+' '+self.subjects[r['subject']]['name']) for word in query)]
        self.count.set_text('ملفات مطابقة: '+str(len(records))+(' · '+self.library.warning if self.library.warning else ''))
        if not records:
            self.list.append(text('لا توجد ملفات مطابقة بعد. افتح الأرشيف أو أضف PDF محفوظًا على جهازك.','empty-state'))
        for record in records:
            card=column(7,'surface-card')
            card.append(text(record['title'],'card-heading'))
            card.append(text(self.subjects[record['subject']]['name']+' · '+KINDS[record['kind']]+' · '+record['year'],'muted small'))
            card.append(text('PDF منزّل من الموقع' if record.get('origin') in ('archive_download','browser_download') else 'ملف محلي أضفته إلى المكتبة','small'))
            actions=row(8)
            open_button=Gtk.Button(label='فتح PDF')
            open_button.connect('clicked',lambda _,r=record:self.open_record(r))
            actions.append(open_button)
            if record['kind']=='paper':
                start=Gtk.Button(label='بدء جلسة تدريب')
                start.connect('clicked',lambda _,r=record:self.start_practice(r))
                actions.append(start)
            remove=Gtk.Button(icon_name='user-trash-symbolic')
            remove.add_css_class('flat');remove.set_tooltip_text('حذف الملف نهائيًا من الجهاز')
            remove.connect('clicked',lambda _,r=record:self.remove_record(r))
            actions.append(remove)
            card.append(actions)
            practiced=Gtk.CheckButton(label='تدرّبت عليه' if record['kind']=='paper' else 'راجعت نموذج الإجابة',active=record.get('practiced') is True)
            practiced.connect('toggled',lambda control,r=record:self.mark(r,control))
            card.append(practiced)
            self.list.append(card)

    def open_record(self,record):
        try: return self.launch(self.library.path_for(record['id']).as_uri())
        except (OSError,ValueError) as exc:self.window.toast(str(exc));return False

    def start_practice(self,record):
        task=practice_task(self.window.schedule,self.window.state,record['subject'],self.window.app.now())
        if task is None:
            self.window.toast('لا توجد جلسة تطبيق غير مكتملة لهذه المادة قبل امتحانها. يمكنك فتح الملف ومراجعته مباشرة.')
            return
        if self.open_record(record):
            self.window.begin_manual(task)
            self.window.views.set_visible_child_name('focus')

    def mark(self,record,control):
        try:self.library.mark_practiced(record['id'],control.get_active())
        except (OSError,ValueError) as exc:
            self.window.toast('تعذّر حفظ حالة الملف: '+str(exc));self.render()

    def remove_record(self,record):
        dialog=Adw.AlertDialog(heading='حذف ملف PDF',
            body=f"سيُحذف الملف «{record['title']}» نهائيًا من جهازك. لا يمكن التراجع عن هذا الإجراء.")
        dialog.add_response('cancel','إلغاء')
        dialog.add_response('delete','حذف نهائيًا')
        dialog.set_response_appearance('delete',Adw.ResponseAppearance.DESTRUCTIVE)
        def response(_,choice):
            if choice!='delete':return
            try:
                self.library.remove(record['id']);self.render()
                self.window.toast('حُذف ملف PDF من جهازك.')
            except (OSError,ValueError) as exc:self.window.toast(str(exc))
        dialog.connect('response',response)
        dialog.present(self)

    def choose_file(self,*_):
        dialog=Gtk.FileDialog(title='اختر ملف أسئلة أو إجابة PDF')
        file_filter=Gtk.FileFilter();file_filter.set_name('PDF');file_filter.add_mime_type('application/pdf');file_filter.add_pattern('*.pdf');file_filter.add_pattern('*.PDF')
        filters=Gio.ListStore.new(Gtk.FileFilter);filters.append(file_filter)
        dialog.set_filters(filters)
        def chosen(dialog,result):
            try:file=dialog.open_finish(result)
            except GLib.Error:return
            path=file.get_path()
            if path:self.import_details(path,file.get_basename())
            else:self.window.toast('اختر ملفًا محفوظًا على هذا الجهاز.')
        dialog.open(self.window,None,chosen)

    def import_details(self,path,name,remote=False,downloaded_from=None,cleanup=False):
        if not self.subjects:
            self.window.toast('أضف مادة من تعديل الخطة قبل إضافة ملف إلى المكتبة.')
            return
        dialog=Adw.Dialog(title='إضافة إلى مكتبة التدريب',content_width=440)
        dialog.add_css_class('brand-dialog')
        body=column(12);body.set_margin_top(20);body.set_margin_bottom(20);body.set_margin_start(20);body.set_margin_end(20)
        title=Gtk.Entry(text=name.rsplit('.',1)[0] if not remote else name);title.set_placeholder_text('عنوان الملف')
        body.append(text('عنوان الملف','card-heading'));body.append(title)
        codes=list(self.subjects)
        subject=Gtk.DropDown.new_from_strings([v['name'] for v in self.subjects.values()])
        selected=self.codes[self.subject.get_selected()]
        current=self.window.active_work()
        if selected is None and current and current.subject in codes:selected=current.subject
        if selected in codes:subject.set_selected(codes.index(selected))
        body.append(text('المادة'));body.append(subject)
        kind=Gtk.DropDown.new_from_strings(list(KINDS.values()))
        body.append(text('نوع الملف'));body.append(kind)
        year=Gtk.Entry(text=ARCHIVE_YEAR)
        body.append(text('سنة الورقة · مثال 2025-2026'));body.append(year)
        error=text('','small');body.append(error)
        busy=[False]
        def closed(*_):
            if cleanup and not busy[0]:
                try:Path(path).unlink(missing_ok=True)
                except OSError as exc:self.window.toast(str(exc))
        dialog.connect('closed',closed)
        save=Gtk.Button(label='تنزيل وحفظ PDF' if remote else 'حفظ نسخة محلية')
        save.add_css_class('suggested-action');body.append(save)
        def submit(*_):
            details=dict(subject=codes[subject.get_selected()],title=title.get_text(),
                         kind=list(KINDS)[kind.get_selected()],year=year.get_text().strip())
            save.set_sensitive(False);self.import_button.set_sensitive(False)
            busy[0]=True;dialog.set_can_close(False)
            def finished(message):
                busy[0]=False;dialog.set_can_close(True)
                self.import_button.set_sensitive(True)
                if message:error.set_text(message);save.set_sensitive(True)
                else:
                    dialog.close();self.render();self.content.set_visible_child_name('library')
                    self.window.toast('حُفظ PDF في مكتبتك المحلية.')
                return False
            def work():
                try:
                    if remote:self.archive.download(path,self.library,**details)
                    else:
                        record=self.library.import_pdf(path,**details)
                        if downloaded_from:self.library.set_source(record['id'],downloaded_from,'browser_download')
                    message=''
                except (OSError,ValueError) as exc:message=str(exc)
                GLib.idle_add(finished,message)
            threading.Thread(target=work,daemon=True).start()
        save.connect('clicked',submit)
        body.append(Gtk.Button(label='إلغاء'))
        body.get_last_child().connect('clicked',lambda *_:dialog.close() if not busy[0] else None)
        dialog.set_child(body);dialog.present(self.window)
