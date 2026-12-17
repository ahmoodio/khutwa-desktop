"""A native GTK 4 WebKit browser for the supplied Ministry archive."""
from pathlib import Path
from urllib.parse import urlparse
import uuid
import gi
gi.require_version('Gtk','4.0')
from gi.repository import Gtk, Gio, GLib, Pango
try:
    gi.require_version('WebKit','6.0')
    from gi.repository import WebKit
except (ValueError,ImportError):
    WebKit=None

from exam_resources import ARCHIVE_URL


def is_pdf_response(mime_type,filename=''):
    return (mime_type or '').split(';',1)[0].strip().lower()=='application/pdf' or filename.lower().endswith('.pdf')


class EmbeddedArchive(Gtk.Box):
    def __init__(self,window,root,on_pdf):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=0,vexpand=True,hexpand=True)
        self.window=window;self.root=Path(root);self.on_pdf=on_pdf
        self.view=None;self.session=None;self.failed=False;self.downloads={}
        self.pdf_uri=None
        toolbar=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=6)
        toolbar.add_css_class('browser-toolbar')
        self.back=self.control(toolbar,'go-previous-symbolic','رجوع',lambda *_:self.view.go_back() if self.view else None)
        self.forward=self.control(toolbar,'go-next-symbolic','تقدم',lambda *_:self.view.go_forward() if self.view else None)
        self.reload=self.control(toolbar,'view-refresh-symbolic','إعادة تحميل الصفحة',self.refresh)
        self.control(toolbar,'go-home-symbolic','الأرشيف بمرشحاتك الأصلية',lambda *_:self.load(ARCHIVE_URL))
        self.save_pdf=self.control(toolbar,'document-save-symbolic','تنزيل PDF المعروض إلى المكتبة',self.download_current_pdf)
        self.save_pdf.set_sensitive(False)
        self.title=Gtk.Label(label='زاويتي · وزارة التعليم',hexpand=True,xalign=0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        toolbar.append(self.title)
        self.control(toolbar,'web-browser-symbolic','فتح الصفحة الحالية في المتصفح',self.external)
        self.append(toolbar)
        self.progress=Gtk.ProgressBar()
        self.progress.add_css_class('daily-progress');self.progress.set_visible(False)
        self.append(self.progress)
        self.status=Gtk.Label(label='',wrap=True,xalign=0)
        self.status.add_css_class('browser-status');self.status.set_visible(False)
        self.append(self.status)
        self.placeholder=Gtk.Label(label='سيُفتح موقع الوزارة هنا عند دخول زاويتي.',vexpand=True,wrap=True)
        self.append(self.placeholder)
        self.back.set_sensitive(False);self.forward.set_sensitive(False)

    def control(self,parent,icon,tooltip,callback):
        button=Gtk.Button(icon_name=icon)
        button.add_css_class('flat');button.set_tooltip_text(tooltip)
        button.connect('clicked',callback);parent.append(button)
        return button

    def ensure_loaded(self):
        if self.view is None:self.load(ARCHIVE_URL)

    def create_view(self):
        if WebKit is None:
            self.placeholder.set_text('المتصفح المضمّن يحتاج webkitgtk-6.0. يمكنك استخدام النص والروابط أو فتح الموقع في المتصفح.')
            return False
        try:
            data=self.root/'session';cache=self.root/'cache'
            data.mkdir(parents=True,exist_ok=True);cache.mkdir(parents=True,exist_ok=True)
            self.session=WebKit.NetworkSession.new(str(data.resolve()),str(cache.resolve()))
            self.session.get_cookie_manager().set_persistent_storage(str((data/'cookies.sqlite').resolve()),WebKit.CookiePersistentStorage.SQLITE)
            self.view=WebKit.WebView(network_session=self.session,hexpand=True,vexpand=True)
            self.view.get_settings().set_enable_javascript(True)
            pdf_viewer=WebKit.Settings.get_all_features().find('PDFJSViewer')
            if pdf_viewer is not None:
                self.view.get_settings().set_feature_enabled(pdf_viewer,True)
            self.view.connect('load-changed',self.load_changed)
            self.view.connect('load-failed',self.load_failed)
            self.view.connect('notify::estimated-load-progress',self.update_progress)
            self.view.connect('notify::title',self.update_title)
            self.view.connect('notify::uri',self.update_title)
            self.view.connect('decide-policy',self.decide_policy)
            self.view.connect('create',self.open_new_window)
            self.view.connect('web-process-terminated',self.process_terminated)
            self.session.connect('download-started',self.download_started)
            self.remove(self.placeholder);self.append(self.view)
            return True
        except (OSError,GLib.Error,TypeError,RuntimeError) as exc:
            self.view=None
            self.placeholder.set_text('تعذّر بدء المتصفح المضمّن: '+str(exc))
            return False

    def load(self,uri):
        if self.view is None and not self.create_view():return
        self.view.load_uri(uri)

    def refresh(self,*_):
        if self.view is None:self.load(ARCHIVE_URL)
        elif self.view.is_loading():self.view.stop_loading()
        else:self.view.reload()

    def external(self,*_):
        uri=self.view.get_uri() if self.view else ARCHIVE_URL
        try:Gio.AppInfo.launch_default_for_uri(uri or ARCHIVE_URL,None)
        except GLib.Error as exc:self.window.toast(str(exc))

    def update_title(self,*_):
        if not self.view:return
        uri=self.view.get_uri() or ARCHIVE_URL
        self.title.set_text(self.view.get_title() or urlparse(uri).hostname or 'زاويتي')
        self.title.set_tooltip_text(uri)
        self.back.set_sensitive(self.view.can_go_back())
        self.forward.set_sensitive(self.view.can_go_forward())

    def update_progress(self,*_):
        if self.view:self.progress.set_fraction(self.view.get_estimated_load_progress())

    def load_changed(self,view,event):
        if event==WebKit.LoadEvent.STARTED:
            self.set_current_pdf(None)
            self.failed=False;self.status.set_visible(False)
            self.progress.set_visible(True);self.reload.set_icon_name('process-stop-symbolic')
            self.reload.set_tooltip_text('إيقاف التحميل')
        elif event==WebKit.LoadEvent.FINISHED:
            self.progress.set_visible(False);self.reload.set_icon_name('view-refresh-symbolic')
            self.reload.set_tooltip_text('إعادة تحميل الصفحة')
        self.update_title()

    def load_failed(self,view,event,uri,error):
        if (error.matches(WebKit.network_error_quark(),WebKit.NetworkError.CANCELLED)
                or error.matches(WebKit.policy_error_quark(),WebKit.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)):
            return True
        self.failed=True
        self.status.set_text('تعذّر تحميل الموقع: '+error.message+' · جرّب إعادة التحميل أو تبويب النص والروابط للنسخة المحفوظة.')
        self.status.set_visible(True)
        self.progress.set_visible(False)
        return False

    def process_terminated(self,view,reason):
        self.status.set_text('توقف عرض الصفحة. اضغط إعادة التحميل لاستعادتها.')
        self.status.set_visible(True);self.progress.set_visible(False)

    def decide_policy(self,view,decision,kind):
        if kind==WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            uri=decision.get_navigation_action().get_request().get_uri()
            decision.ignore()
            GLib.idle_add(self.navigate_popup,uri)
            return True
        if kind==WebKit.PolicyDecisionType.RESPONSE:
            response=decision.get_response()
            if is_pdf_response(response.get_mime_type()):
                self.set_current_pdf(response.get_uri())
                headers=response.get_http_headers()
                disposition=headers.get_one('Content-Disposition') if headers else None
                attachment=isinstance(disposition,str) and disposition.lower().lstrip().startswith('attachment')
                # Render iframe/object PDFs too: downloading these empties the
                # Ministry preview frame. Explicit top-level attachments still
                # follow WebKit's normal download handling.
                if not attachment or not decision.is_main_frame_main_resource():
                    decision.use()
                    return True
        return False

    def set_current_pdf(self,uri):
        self.pdf_uri=uri
        self.save_pdf.set_sensitive(bool(uri))

    def download_current_pdf(self,*_):
        if self.view and self.pdf_uri:
            self.view.download_uri(self.pdf_uri)

    def navigate_popup(self,uri):
        if uri and uri!='about:blank':self.load(uri)
        return False

    def open_new_window(self,view,action):
        GLib.idle_add(self.navigate_popup,action.get_request().get_uri())
        return None

    def download_started(self,session,download):
        self.downloads[download]=dict(failed=False,path=None,name='ورقة تدريب.pdf')
        download.connect('decide-destination',self.download_destination)
        download.connect('received-data',self.download_progress)
        download.connect('failed',self.download_failed)
        download.connect('finished',self.download_finished)

    def download_destination(self,download,filename):
        record=self.downloads[download]
        response=download.get_response()
        if not is_pdf_response(response.get_mime_type() if response else '',filename):
            record['failed']=True
            download.cancel()
            self.window.toast('هذا التنزيل ليس PDF. استخدم فتح الصفحة في المتصفح لتنزيل أنواع أخرى.')
            return True
        try:
            folder=self.root/'downloads';folder.mkdir(parents=True,exist_ok=True)
            path=(folder/(uuid.uuid4().hex+'.pdf')).resolve()
            record.update(path=path,name=filename or 'ورقة تدريب.pdf')
            # WebKit 6 uses a filesystem path, unlike the older GTK 3 API.
            download.set_destination(str(path))
            self.status.set_text('جارٍ تنزيل PDF…');self.status.set_visible(True)
        except OSError as exc:
            record['failed']=True;download.cancel();self.window.toast(str(exc))
        return True

    def download_progress(self,download,length):
        if not self.downloads[download]['failed']:
            self.status.set_text('جارٍ تنزيل PDF · '+str(round(download.get_estimated_progress()*100))+'٪')

    def download_failed(self,download,error):
        record=self.downloads[download]
        if not record['failed']:self.window.toast('تعذّر تنزيل الملف: '+error.message)
        record['failed']=True
        self.status.set_text('لم يكتمل تنزيل الملف. يمكنك المحاولة مجددًا.');self.status.set_visible(True)

    def download_finished(self,download):
        record=self.downloads.pop(download)
        path=record['path']
        if record['failed']:
            if path:path.unlink(missing_ok=True)
            return
        if path and path.is_file():
            self.status.set_text('اكتمل تنزيل PDF. اختر المادة لإضافته إلى مكتبتك.')
            self.status.set_visible(True)
            self.on_pdf(str(path),record['name'],download.get_request().get_uri())
