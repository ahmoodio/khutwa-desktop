"""Cross-platform Qt desktop shell. The remote browser never receives the app bridge."""
import argparse
from pathlib import Path
import json
import os
import sys
import threading
import uuid

# Qt WebEngine's GPU thread can abort on some Linux/Wayland drivers.
# Select software rendering before importing Qt; set KHUTWA_ENABLE_GPU=1
# before launch to explicitly opt back into accelerated rendering.
def configure_linux_graphics():
    if not sys.platform.startswith('linux') or os.environ.get('KHUTWA_ENABLE_GPU')=='1':
        return
    flags=os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS','').split()
    if '--disable-gpu' not in flags:flags.append('--disable-gpu')
    os.environ['QTWEBENGINE_CHROMIUM_FLAGS']=' '.join(flags)
    os.environ.setdefault('QT_QUICK_BACKEND','software')
    os.environ.setdefault('QT_OPENGL','software')


configure_linux_graphics()

from qt_compat import *
from desktop_service import DesktopService
from app_version import VERSION
from portable_data import prepare_data_dir,prepare_appimage_data_dir,is_ui_entry
from exam_resources import ARCHIVE_URL


def asset_root():return Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))


def portable_root():
    if not getattr(sys,'frozen',False):return Path(__file__).resolve().parent
    if sys.platform.startswith('linux') and os.environ.get('APPIMAGE'):
        return Path(os.environ['APPIMAGE']).resolve().parent/'Khutwa'
    executable=Path(sys.executable).resolve()
    if sys.platform=='darwin':
        for parent in executable.parents:
            if parent.suffix=='.app':return parent.parent
    return executable.parent


class LocalPage(QWebEnginePage):
    def __init__(self,profile,root,parent):super().__init__(profile,parent);self.root=root.resolve()
    def acceptNavigationRequest(self,url,kind,is_main_frame):
        if not is_main_frame:return True
        return url.isLocalFile() and (is_ui_entry(self.root,url.toLocalFile()) or Path(url.toLocalFile()).resolve()==(self.root/'ui/browser-header.html').resolve())


class Bridge(QObject):
    completed=Signal(str)
    stateChanged=Signal(str)
    fileReady=Signal(str)
    navigate=Signal(str)
    toast=Signal(str)

    def __init__(self,shell):super().__init__(shell);self.shell=shell;self.jobs={}

    def error(self,exc):
        text=str(exc)
        key=self.shell.service.api_key
        return text.replace(key,'[مفتاح مخفي]') if key else text

    def execute(self,command,args):
        shell=self.shell
        if command=='snapshot':shell.selected_day=args.get('day')
        if command=='open_browser':shell.open_browser(args.get('url',ARCHIVE_URL));return True
        if command=='dashboard':shell.show_dashboard(args.get('page','focus'));return True
        if command=='choose_pdf':return shell.choose_pdf()
        if command=='open_pdf':
            shell.open_browser(QUrl.fromLocalFile(str(shell.service.library.path_for(args['id']))).toString());return True
        if command=='open_external':QDesktopServices.openUrl(QUrl(args['url']));return True
        if command=='floating':shell.toggle_floating();return True
        if command=='export_pdf':shell.export_pdf();return True
        if command=='notify_test':shell.notify('خُطوة','التنبيهات جاهزة');return True
        if command=='draft_save' and (shell.downloads or any(c=='import_pdf' for c in self.jobs.values())):
            raise ValueError('انتظر اكتمال تنزيل أو استيراد PDF قبل تطبيق الخطة.')
        if command=='import_pdf':
            token=args.get('token');item=shell.files.get(token)
            if not item:raise ValueError('اختر ملف PDF أولًا.')
            record=shell.service.import_pdf(item['path'],args,item.get('url'))
            if item.get('temporary'):Path(item['path']).unlink(missing_ok=True)
            shell.files.pop(token,None)
            return record
        return shell.service.dispatch(command,args)

    @Slot(str,result=str)
    def request(self,raw):
        try:
            data=json.loads(raw);command=data['command'];args=data.get('args',{})
            if command in ('ai_generate','curriculum_generate','archive_fetch','download_pdf','ai_key_load','ai_forget','import_pdf'):
                raise ValueError('هذا الإجراء يحتاج التنفيذ في الخلفية.')
            return json.dumps(dict(ok=True,result=self.execute(command,args)),ensure_ascii=False)
        except Exception as exc:return json.dumps(dict(ok=False,error=self.error(exc)),ensure_ascii=False)

    @Slot(str)
    def begin(self,raw):
        try:data=json.loads(raw);identity=data['id'];command=data['command'];args=data.get('args',{})
        except (ValueError,KeyError):return
        if command not in ('ai_generate','curriculum_generate','archive_fetch','download_pdf','ai_key_load','ai_forget','import_pdf'):
            self.completed.emit(json.dumps(dict(id=identity,ok=False,error='هذا الإجراء لا يعمل في الخلفية.')));return
        self.jobs[identity]=command
        def work():
            try:result=dict(id=identity,ok=True,result=self.execute(command,args))
            except Exception as exc:result=dict(id=identity,ok=False,error=self.error(exc))
            if not self.shell.closing:self.completed.emit(json.dumps(result,ensure_ascii=False))
        threading.Thread(target=work,daemon=True).start()


class BrowserHeaderBridge(QObject):
    stateChanged=Signal(str)

    def __init__(self,shell):super().__init__(shell);self.shell=shell

    @Slot(str)
    def action(self,name):
        shell=self.shell
        if name=='home':shell.show_dashboard('library')
        elif name=='back':shell.browser.back()
        elif name=='forward':shell.browser.forward()
        elif name=='reload':shell.browser.reload()
        elif name=='theme':shell.toggle_browser_theme()
        elif name=='timer':shell.toggle_floating()
        elif name=='external':QDesktopServices.openUrl(shell.browser.url())

    @Slot(result=str)
    def state(self):
        return json.dumps(dict(theme=self.shell.service.state.data.get('theme','dark'),title=self.shell.browser.title() if self.shell.browser else '',loading=False),ensure_ascii=False)


class FloatingTimer(QDialog):
    def __init__(self,shell):
        super().__init__(shell,Qt.WindowType.Window|Qt.WindowType.WindowStaysOnTopHint)
        self.shell=shell;self.token=''
        self.setWindowTitle('خُطوة · التركيز');self.setMinimumWidth(320)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout=QVBoxLayout(self);layout.setContentsMargins(24,24,24,24);layout.setSpacing(12)
        self.subject=QLabel();self.subject.setTextFormat(Qt.TextFormat.PlainText);self.subject.setWordWrap(True);layout.addWidget(self.subject)
        self.timer=QLabel('00:00');self.timer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer.setStyleSheet('font: 500 48px monospace; color:#9dd8ba');layout.addWidget(self.timer)
        self.topic=QLabel();self.topic.setTextFormat(Qt.TextFormat.PlainText);self.topic.setWordWrap(True);layout.addWidget(self.topic)
        controls=QHBoxLayout();layout.addLayout(controls)
        self.done=QPushButton('تمت المراجعة');self.done.clicked.connect(lambda:self.action('complete'));controls.addWidget(self.done)
        self.pause=QPushButton('إيقاف');self.pause.clicked.connect(lambda:self.action('pause'));controls.addWidget(self.pause)
        self.setStyleSheet('QDialog{background:#191d1a;color:#eef2ed}QLabel{color:#eef2ed;font-size:15px}QPushButton{padding:10px;border:1px solid #39443b;border-radius:8px;background:#29342c;color:#eef2ed}')

    def update_view(self,data):
        self.token=data['token'];self.subject.setText(data['subject']);self.timer.setText(data['timer']);self.topic.setText(data['topic'])
        self.done.setEnabled(data['can_complete']);self.done.setText(data['complete_label'])
        self.pause.setVisible(data['can_pause']);self.pause.setText(data['pause_label'])

    def action(self,action):
        try:self.shell.service.dispatch('timer_action',dict(action=action,token=self.token));self.shell.tick()
        except Exception as exc:self.shell.bridge.toast.emit(str(exc))

    def closeEvent(self,event):
        self.shell.service.dispatch('settings',{'floating_enabled':False});event.accept()


class MainWindow(QMainWindow):
    def __init__(self,service):
        super().__init__();self.service=service;self.closing=False;self.files={};self.downloads={};self.selected_day=None
        self.setWindowTitle('خُطوة · مساحة المذاكرة');self.resize(1320,900);self.setMinimumSize(800,620)
        self.icon=QIcon(str(asset_root()/'brand/assets/khutwa-icon-128.png'));self.setWindowIcon(self.icon)
        self.stack=QStackedWidget();self.setCentralWidget(self.stack)
        self.bridge=Bridge(self);self.bridge.completed.connect(self.job_finished)
        self.ui=QWebEngineView()
        self.ui_profile=QWebEngineProfile(self)
        self.ui.setPage(LocalPage(self.ui_profile,asset_root(),self.ui))
        self.channel=QWebChannel(self.ui.page());self.channel.registerObject('khutwa',self.bridge);self.ui.page().setWebChannel(self.channel)
        self.ui.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,False)
        self.stack.addWidget(self.ui)
        self.ui.load(QUrl.fromLocalFile(str(asset_root()/'ui/index.html')))
        self.browser_container=None;self.browser=None
        self.floating=FloatingTimer(self)
        self.print_views=[]
        self.tray=None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(self.icon,self);menu=QMenu()
            menu.addAction('فتح خُطوة',lambda:(self.show(),self.raise_(),self.activateWindow()))
            menu.addAction('إنهاء',self.quit_app);self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda reason:self.show() if reason==QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show()
        for sequence,page in [('Ctrl+1','focus'),('Ctrl+2','plan'),('Ctrl+E','plan'),('Ctrl+L','library')]:
            shortcut=QShortcut(QKeySequence(sequence),self);shortcut.activated.connect(lambda p=page:self.show_dashboard(p))
        QShortcut(QKeySequence.StandardKey.Quit,self).activated.connect(self.quit_app)
        QShortcut(QKeySequence('Ctrl+M'),self).activated.connect(self.toggle_floating)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(1000)
        self.manual_notice=None

    def job_finished(self,raw):
        try:identity=json.loads(raw)['id'];self.bridge.jobs.pop(identity,None)
        except (ValueError,KeyError):pass
        self.tick()

    def show_dashboard(self,page='focus'):
        self.stack.setCurrentWidget(self.ui);self.show();self.raise_();self.bridge.navigate.emit(page)

    def build_browser(self):
        self.browser_container=QWidget();layout=QVBoxLayout(self.browser_container);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.browser_header=QWebEngineView();self.browser_header.setFixedHeight(84)
        self.header_profile=QWebEngineProfile(self)
        self.browser_header.setPage(LocalPage(self.header_profile,asset_root(),self.browser_header))
        self.header_bridge=BrowserHeaderBridge(self)
        self.header_channel=QWebChannel(self.browser_header.page());self.header_channel.registerObject('header',self.header_bridge)
        self.browser_header.page().setWebChannel(self.header_channel)
        self.browser_header.load(QUrl.fromLocalFile(str(asset_root()/'ui/browser-header.html')))
        layout.addWidget(self.browser_header)
        self.browser_status=QLabel();self.browser_status.setTextFormat(Qt.TextFormat.PlainText);self.browser_status.hide();layout.addWidget(self.browser_status)
        self.browser=QWebEngineView()
        self.browser_profile=QWebEngineProfile('KhutwaBrowser',self)
        root=self.service.data/'exam-resources/qt-browser';root.mkdir(parents=True,exist_ok=True)
        self.browser_profile.setPersistentStoragePath(str(root/'session'));self.browser_profile.setCachePath(str(root/'cache'))
        self.browser.setPage(QWebEnginePage(self.browser_profile,self.browser))
        self.browser.settings().setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled,True)
        self.browser.settings().setAttribute(QWebEngineSettings.WebAttribute.PdfViewerEnabled,True)
        self.browser.page().newWindowRequested.connect(lambda request:request.openIn(self.browser.page()))
        self.browser_profile.downloadRequested.connect(self.download_requested)
        self.browser.titleChanged.connect(lambda title:self.update_browser_header())
        self.browser.loadStarted.connect(self.browser_load_started)
        self.browser.loadFinished.connect(self.browser_load_finished)
        layout.addWidget(self.browser,1);self.stack.addWidget(self.browser_container)
        self.sync_browser_theme(self.service.state.data.get('theme','dark'))

    def update_browser_header(self,loading=False):
        if hasattr(self,'header_bridge'):
            self.header_bridge.stateChanged.emit(json.dumps(dict(theme=self.service.state.data.get('theme','dark'),title=self.browser.title() or 'ملفات الاختبارات الماضية',loading=loading),ensure_ascii=False))

    def sync_browser_theme(self,theme):
        if getattr(self,'browser_theme',None)==theme:return
        self.browser_theme=theme
        self.update_browser_header()

    def toggle_browser_theme(self):
        current=self.service.state.data.get('theme','dark')
        self.service.dispatch('settings',{'theme':'light' if current!='light' else 'dark'})
        self.tick()

    def browser_load_started(self):
        self.update_browser_header(loading=True);self.browser_status.hide()

    def browser_load_finished(self,ok):
        self.update_browser_header()
        self.browser_status.setText('' if ok else 'تعذّر تحميل الصفحة؛ يمكنك إعادة المحاولة أو فتحها خارجيًا')
        self.browser_status.setVisible(not ok)

    def open_browser(self,url=ARCHIVE_URL):
        if self.browser is None:self.build_browser()
        self.stack.setCurrentWidget(self.browser_container)
        target=QUrl(url)
        if self.browser.url()!=target:self.browser.setUrl(target)

    def choose_pdf(self):
        filename,_=QFileDialog.getOpenFileName(self,'اختر ملف PDF',str(self.service.data),'PDF (*.pdf *.PDF)')
        if not filename:return None
        token=uuid.uuid4().hex;self.files[token]=dict(path=filename,temporary=False)
        return dict(token=token,name=Path(filename).stem)

    def download_requested(self,download):
        if not (download.mimeType()=='application/pdf' or download.downloadFileName().lower().endswith('.pdf')):
            download.cancel();self.browser_status.setText('المكتبة تستقبل PDF؛ يمكنك فتح المتصفح لتنزيل أنواع أخرى');return
        directory=self.service.data/'exam-resources/browser-downloads';directory.mkdir(parents=True,exist_ok=True)
        identity=uuid.uuid4().hex;filename=identity+'.pdf';suggested=download.downloadFileName()
        self.downloads[identity]=download
        download.setDownloadDirectory(str(directory));download.setDownloadFileName(filename)
        def changed(state):
            if state==QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
                self.downloads.pop(identity,None)
                self.files[identity]=dict(path=str(directory/filename),temporary=True,url=download.url().toString())
                self.show_dashboard('library');self.bridge.fileReady.emit(json.dumps(dict(token=identity,name=Path(suggested).stem),ensure_ascii=False))
            elif state in (QWebEngineDownloadRequest.DownloadState.DownloadCancelled,QWebEngineDownloadRequest.DownloadState.DownloadInterrupted):
                self.downloads.pop(identity,None);(directory/filename).unlink(missing_ok=True)
                self.browser_status.setText('لم يكتمل تنزيل PDF؛ يمكنك المحاولة مجددًا')
        download.stateChanged.connect(changed);download.accept()

    def export_pdf(self):
        directory=self.service.data/'exports';directory.mkdir(exist_ok=True)
        filename,_=QFileDialog.getSaveFileName(self,'حفظ الجدول PDF',str(directory/'Khutwa-Plan.pdf'),'PDF (*.pdf)')
        if not filename:return
        if not filename.lower().endswith('.pdf'):filename+='.pdf'
        view=QWebEngineView();self.print_views.append(view)
        def finished(path,ok):
            if ok:self.bridge.toast.emit('حُفظ الجدول PDF')
            else:self.bridge.toast.emit('تعذّر حفظ PDF')
            self.print_views.remove(view);view.deleteLater()
        view.page().pdfPrintingFinished.connect(finished)
        view.loadFinished.connect(lambda ok:view.page().printToPdf(filename) if ok else finished(filename,False))
        view.setHtml(self.service.report_html())

    def toggle_floating(self):
        visible=not self.floating.isVisible();self.service.dispatch('settings',{'floating_enabled':visible})
        self.floating.setVisible(visible)
        if visible:self.floating.update_view(self.service.snapshot()['timer'])

    def notify(self,title,body):
        if not self.service.state.data['notifications']:return
        if self.tray:self.tray.showMessage(title,body,QSystemTrayIcon.MessageIcon.Information,5000)
        else:self.bridge.toast.emit(title+' · '+body)

    def tick(self):
        if self.closing:return
        try:
            with self.service.lock:
                for notice in self.service.alerts.poll(self.service.clock()):
                    self.notify(notice.title,notice.body)
                    if self.service.state.data['sound']:QApplication.beep()
                manual=self.service.state.manual
                if manual and manual.remaining(self.service.clock())==0 and not manual.paused and self.manual_notice!=manual.session_id:
                    self.manual_notice=manual.session_id;self.notify('انتهى وقت الجلسة','سجّل ما أنجزته من المؤقت')
            data=self.service.snapshot(self.selected_day)
            self.sync_browser_theme(data['settings'].get('theme','dark'))
            self.bridge.stateChanged.emit(json.dumps(data,ensure_ascii=False))
            wanted=data['settings']['floating_enabled']
            if self.floating.isVisible()!=wanted:self.floating.setVisible(wanted)
            above=data['settings']['floating_above']
            if bool(self.floating.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)!=above:
                self.floating.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,above)
                if wanted:self.floating.show()
            if self.floating.isVisible():self.floating.update_view(data['timer'])
        except Exception as exc:self.bridge.toast.emit(self.bridge.error(exc))

    def closeEvent(self,event):
        self.service.state.save()
        if self.service.state.data['background'] and self.tray and not self.closing:
            self.hide();event.ignore()
        else:self.quit_app();event.accept()

    def quit_app(self):
        self.closing=True;self.service.cancel_ai.set();self.service.state.save()
        if self.tray:self.tray.hide()
        QApplication.instance().quit()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--version',action='version',version='Khutwa '+VERSION)
    parser.add_argument('--state-dir');parser.add_argument('--check',action='store_true')
    parser.add_argument('--smoke-test',action='store_true')
    parser.add_argument('--quit-after',type=float);parser.add_argument('--background',action='store_true')
    args=parser.parse_args()
    if args.check:
        root=asset_root()
        for name in ('schedule.json','ui/index.html','ui/app.js','ui/app.css','ui/browser-header.html','ui/motion.js'):
            if not (root/name).is_file():raise RuntimeError('Missing bundled asset: '+name)
        print('Desktop dependencies and assets available:',BINDING);return 0
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts,True)
    application=QApplication(sys.argv[:1]);application.setApplicationName('Khutwa');application.setApplicationVersion(VERSION);application.setOrganizationName('Khutwa')
    root=portable_root()
    try:
        if args.state_dir:data=prepare_data_dir(root,args.state_dir)
        elif sys.platform.startswith('linux') and os.environ.get('APPIMAGE'):
            data=prepare_appimage_data_dir(root,Path(sys.executable).resolve().parent/'data')
        else:data=prepare_data_dir(root)
        data.mkdir(parents=True,exist_ok=True)
    except OSError as exc:
        QMessageBox.critical(None,'خُطوة','تعذّر حفظ بيانات التطبيق. انسخ المجلد كاملًا إلى Documents أو مجلد قابل للكتابة، ثم شغّله خارج ملف ZIP أو DMG.\n'+str(exc))
        return 1
    lock=QLockFile(str(data/'desktop.lock'))
    if not lock.tryLock(100):
        QMessageBox.information(None,'خُطوة','هذه النسخة تعمل بالفعل؛ افتح نافذتها أو أغلقها أولًا.');return 1
    service=DesktopService(asset_root(),data)
    window=MainWindow(service)
    if not args.background or not window.tray:window.show()
    application.aboutToQuit.connect(lambda:(service.cancel_ai.set(),service.state.save()))
    if service.state.data['floating_enabled']:window.floating.show()
    if args.smoke_test:
        probe={'stage':'focus','success':False,'verified':[]}
        expected_days=(service.schedule.end_date-service.schedule.start_date).days+1
        def record_probe():
            (service.data/'smoke-test.json').write_text(json.dumps(probe),encoding='utf-8')
        def received(raw):
            try:
                value=json.loads(raw or '{}');probe['screen']=value
                if probe['stage']=='focus' and value.get('focus'):
                    probe['verified'].append('focus');probe['stage']='plan';window.show_dashboard('plan')
                elif probe['stage']=='plan' and value.get('days')==expected_days:
                    probe['verified'].append('plan');probe['stage']='browser';window.build_browser();window.stack.setCurrentWidget(window.browser_container)
                elif probe['stage']=='browser' and value.get('browser'):
                    probe['verified'].append('browser');probe['stage']='library'
                    window.browser_header.page().runJavaScript("document.querySelector('[data-action=home]').click()")
                elif probe['stage']=='library' and value.get('library'):
                    probe['verified'].append('library');probe['success']=True;record_probe();window.closing=True;application.exit(0);return
                record_probe()
            except (TypeError,ValueError) as exc:probe['error']=str(exc);record_probe()
            QTimer.singleShot(250,check_screen)
        def check_screen():
            view=window.browser_header if probe['stage']=='browser' else window.ui
            view.page().runJavaScript("JSON.stringify({focus:!!document.getElementById('timer-clock'),days:document.querySelectorAll('[data-day-section]').length,browser:!!window.khutwaHeaderReady&&document.querySelector('h1')?.textContent==='ملفات الاختبارات الماضية',library:document.getElementById('page-label')?.textContent==='ملفات الاختبارات الماضية'})",received)
        def failed_probe():
            if not probe['success']:record_probe();window.closing=True;application.exit(2)
        record_probe();QTimer.singleShot(500,check_screen);QTimer.singleShot(20000,failed_probe)
    elif args.quit_after:QTimer.singleShot(int(args.quit_after*1000),window.quit_app)
    code=application.exec();lock.unlock();return code


if __name__=='__main__':raise SystemExit(main())
