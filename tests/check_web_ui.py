"""Browser checks against the real DesktopService in an isolated test profile.

The test bridge replaces only Qt's transport; all planner mutations use Python.
Run: python -m pip install playwright && python -m playwright install chromium
     python tests/check_web_ui.py
"""
from pathlib import Path
from datetime import datetime
from tempfile import TemporaryDirectory
import json
import sys
from urllib.parse import urlparse,unquote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop_service import DesktopService
from core import ZONE
from playwright.sync_api import sync_playwright,expect
import re
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'ui-checks';OUT.mkdir(exist_ok=True)
INIT=r'''(() => {
 const signal=()=>({callbacks:[],connect(fn){this.callbacks.push(fn)},emit(v){this.callbacks.forEach(fn=>fn(v))}});
 const completed=signal();
 const bridge={completed,stateChanged:signal(),fileReady:signal(),navigate:signal(),toast:signal(),
 request(raw,done){window.khutwaTestRequest(raw).then(done)},
 begin(raw){window.khutwaTestBegin(raw).then(value=>completed.emit(value))}};
 window.qt={webChannelTransport:{}};
 window.QWebChannel=class {constructor(transport,ready){ready({objects:{khutwa:bridge}})}};
})();'''

with TemporaryDirectory(prefix='khutwa-web-check-') as profile,sync_playwright() as playwright:
    service=DesktopService(ROOT,profile,clock=lambda:datetime(2026,12,17,13,5,tzinfo=ZONE))
    service.dispatch('settings',{'theme':'dark'})
    def request(raw):
        item=json.loads(raw)
        try:return json.dumps(dict(ok=True,result=service.dispatch(item['command'],item.get('args'))),ensure_ascii=False)
        except Exception as exc:return json.dumps(dict(ok=False,error=str(exc)),ensure_ascii=False)
    def begin(raw):
        item=json.loads(raw)
        if item['command']!='curriculum_generate':return json.dumps(dict(id=item['id'],ok=False,error='اختبار فشل الاتصال دون إرسال طلب خارجي'))
        proposal=dict(summary='فهرس للمراجعة',subjects=[dict(name='علوم الأرض',priority='standard',hardness_rank=0,scope='فهرس من نص الطالب',study_mode='full',units=[dict(title='الصخور',topics=['التجوية','التعرية'],pages='ص 5–12')])])
        try:
            with patch('gemini_planner.request_json',return_value=proposal):result=service.dispatch('curriculum_generate',item.get('args'))
            return json.dumps(dict(id=item['id'],ok=True,result=result),ensure_ascii=False)
        except Exception as exc:return json.dumps(dict(id=item['id'],ok=False,error=str(exc)),ensure_ascii=False)
    browser=playwright.chromium.launch(headless=True,args=['--disable-gpu'])
    page=browser.new_page(viewport={'width':1320,'height':1000})
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.expose_function('khutwaTestRequest',request)
    page.expose_function('khutwaTestBegin',begin)
    page.add_init_script(INIT)
    def route_resource(route):
        name=unquote(urlparse(route.request.url).path).lstrip('/')
        path=(ROOT/name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():route.abort();return
        if path.name=='index.html':
            content=path.read_text().replace('  <script src="qrc:///qtwebchannel/qwebchannel.js" defer></script>','')
            route.fulfill(body=content,content_type='text/html')
        else:route.fulfill(path=str(path))
    page.route('**/*',route_resource)
    try:
        page.goto('http://localhost/ui/index.html')
        page.locator('#timer-clock').wait_for()
        assert page.locator('.exam-item').count()==8,'All upcoming exams are reachable'
        # Real completion, not an animation granting credit.
        checkbox=page.locator('[data-complete]').first
        identity=checkbox.get_attribute('data-complete');checkbox.check()
        expect(page.locator(f'[data-task-id="{identity}"]')).to_have_class(re.compile(r"\bcomplete\b"))
        assert identity in service.state.completed
        # Theme wipe and persisted theme.
        page.locator('#theme-button').click();expect(page.locator("html")).to_have_attribute("data-theme","light")
        assert service.state.data['theme']=='light'
        page.screenshot(path=str(OUT/'focus-light.png'),full_page=True,animations='disabled')
        page.locator('#theme-button').click();expect(page.locator("html")).to_have_attribute("data-theme","dark")
        # Every view, keyboard focus, overflow across three viewport sizes.
        for width in (1320,768,390):
            page.set_viewport_size({'width':width,'height':900})
            for name in ('plan','subjects','gemini','library','progress','settings','focus'):
                page.locator(f'[data-page="{name}"]').click()
                expect(page.locator('#page-label')).to_have_text({'plan':'خطة المذاكرة','subjects':'المواد','gemini':'توليد جدول','library':'ملفات الاختبارات الماضية','progress':'إنجازي','settings':'الإعدادات','focus':'التركيز'}[name])
                page.wait_for_timeout(100)
                overflow=page.evaluate('document.documentElement.scrollWidth>innerWidth+1')
                if overflow:
                    print('OVERFLOW:',page.evaluate("[...document.querySelectorAll('body *')].map(n=>({tag:n.tagName,cls:n.className,x:n.getBoundingClientRect().x,width:n.getBoundingClientRect().width})).filter(n=>n.x<-.5||n.x+n.width>innerWidth+.5).slice(0,20)"),flush=True)
                assert not overflow,f'{name} overflows at {width}px'
            if width==390:
                options=page.locator('.task-options').first
                options.click()
                assert options.get_attribute('aria-expanded')=='true'
                assert page.locator('.task-row.swipe-open .task-actions').first.is_visible()
                options.click()
                page.locator('.task-row').first.evaluate("row=>{row.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,pointerType:'touch',clientX:230,clientY:200}));row.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,pointerType:'touch',clientX:110,clientY:202}));}")
                assert page.locator('.task-row').first.get_attribute('class').find('swipe-open')>=0
            page.locator('[data-action="exam-next"]').click()
            page.wait_for_timeout(350)
            page.evaluate('window.scrollTo(0,0)')
            page.screenshot(path=str(OUT/f'focus-{width}.png'),full_page=False,animations='disabled')
        page.set_viewport_size({'width':1320,'height':1000})
        page.locator('[data-page="plan"]').click();page.locator('[data-day-section]').first.wait_for()
        assert page.locator('[data-day-section]').count()==14
        day=page.locator('[data-day-section]').first
        day.locator('[data-action="day-settings"]').click()
        page.locator('#day-form').wait_for()
        first=page.locator('.priority-choice').first
        first_code=first.get_attribute('data-code')
        first.locator('input').check();first.locator('[data-priority-move="down"]').click()
        assert page.locator('.priority-choice').nth(1).get_attribute('data-code')==first_code
        rows=page.locator('.priority-choice')
        page.wait_for_timeout(350)
        rows.nth(1).locator('[data-drag-priority]').drag_to(rows.nth(0))
        assert rows.nth(0).get_attribute('data-code')==first_code
        page.locator('#day-form button[type="submit"]').click();expect(page.locator('#modal')).not_to_be_visible()
        assert service.dirty
        page.locator('[data-action="draft-reset"]').click()
        page.wait_for_timeout(150)
        assert not service.dirty
        # Failed Gemini request leaves the live plan unchanged and form usable.
        original=service.store.current_path().read_bytes()
        page.locator('[data-page="gemini"]').click();page.locator('#ai-form').wait_for()
        page.locator('#ai-form [name="key"]').fill('test-key')
        page.locator('#ai-form button[type="submit"]').click()
        expect(page.locator('#ai-status')).to_contain_text('اختبار')
        assert page.locator('#ai-form button[type="submit"]').is_enabled()
        assert service.store.current_path().read_bytes()==original
        # Real delete collapse followed by discard restores the schedule.
        page.locator('[data-page="plan"]').click();page.locator('[data-day-section]').first.wait_for()
        day=page.locator('[data-day-section]').first
        if day.get_attribute('open') is None:day.locator('summary').click()
        before=len(service.draft_data()['events'])
        day.locator('[data-action="event-remove"]').first.click()
        page.wait_for_timeout(400)
        assert len(service.draft_data()['events'])==before-1
        page.locator('[data-action="draft-reset"]').click();page.wait_for_timeout(150)
        assert len(service.draft_data()['events'])==before
        # Manual subjects/units and reviewed AI import use the real Python service.
        page.locator('[data-page="subjects"]').click();page.locator('.archived-subjects').wait_for()
        page.locator('.archived-subjects>summary').click()
        biology=page.locator('[data-archived-code="BIO"]')
        expect(biology).to_be_visible()
        biology.locator('[data-action="subject-edit"]').click()
        page.locator('[data-action="unit-new"]').click()
        page.locator('.unit-editor [name="unit_title"]').fill('الجزيئات الحيوية')
        page.locator('.unit-editor [name="unit_topics"]').fill('الماء\nالبروتينات')
        page.locator('.unit-editor [name="unit_pages"]').fill('ص 10–20')
        page.locator('#subject-form button[type="submit"]').click();expect(page.locator('#modal')).not_to_be_visible()
        assert service.draft_data()['subjects']['BIO']['archived']
        assert service.draft_data()['subjects']['BIO']['units'][0]['topics']==['الماء','البروتينات']
        page.locator('.archived-subjects>summary').click()
        biology.locator('[data-action="subject-restore"]').click()
        expect(page.locator('[data-subject-code="BIO"]')).to_be_visible()
        page.locator('[data-subject-code="BIO"] [data-action="subject-exam"]').click()
        expect(page.locator('#event-form [name="subject"]')).to_have_value('BIO')
        expect(page.locator('#event-form [name="kind"]')).to_have_value('exam')
        page.locator('[data-action="modal-close"]').first.click()
        page.locator('[data-action="subject-new"]').click()
        page.locator('#subject-form [name="name"]').fill('الجغرافيا')
        page.locator('[data-action="unit-new"]').click()
        page.locator('.unit-editor [name="unit_title"]').fill('المناخ')
        page.locator('.unit-editor [name="unit_topics"]').fill('الطقس\nالأمطار')
        page.locator('#subject-form button[type="submit"]').click();expect(page.locator('#modal')).not_to_be_visible()
        assert any(x['name']=='الجغرافيا' and x['units'][0]['title']=='المناخ' for x in service.draft_data()['subjects'].values())
        page.locator('[data-action="curriculum-new"]').click()
        page.locator('#curriculum-form [name="key"]').fill('test-key')
        page.locator('#curriculum-form [name="instructions"]').fill('علوم الأرض؛ الصخور: التجوية والتعرية، ص 5–12')
        page.locator('#curriculum-form button[type="submit"]').click()
        page.locator('#curriculum-review').wait_for()
        assert not any(x['name']=='علوم الأرض' for x in service.draft_data()['subjects'].values())
        page.locator('#curriculum-review button[type="submit"]').click()
        expect(page.locator('#curriculum-review')).not_to_be_visible()
        assert any(x['name']=='علوم الأرض' and x['units'][0]['topics']==['التجوية','التعرية'] for x in service.draft_data()['subjects'].values())
        page.locator('[data-action="draft-save"]').click()
        page.wait_for_timeout(200)
        assert any(x['name']=='الجغرافيا' for x in service.schedule.subjects.values())
        assert service.schedule.subjects['BIO']['units'][0]['pages']=='ص 10–20'
        page.locator('#subject-search').fill('علوم الأرض')
        page.locator('.units-list>summary').click()
        page.evaluate('window.scrollTo(0,0)')
        page.screenshot(path=str(OUT/'subjects-desktop.png'),animations='disabled')
        page.set_viewport_size({'width':390,'height':900})
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+1')
        page.screenshot(path=str(OUT/'subjects-narrow.png'),animations='disabled')
        page.locator('.subject-entry [data-action="subject-edit"]').click()
        expect(page.locator('#subject-form')).to_be_visible()
        expect(page.locator('.unit-editor [name="unit_title"]')).to_have_value('الصخور')
        footer=page.locator('.modal-footer').bounding_box()
        assert 0<=footer['y'] and footer['y']+footer['height']<=901,'Unit editor actions are outside the viewport'
        page.locator('[data-action="modal-close"]').first.click()
        # Reduced motion keeps all interactions operational.
        page.emulate_media(reduced_motion='reduce')
        page.locator('#theme-button').click();page.wait_for_timeout(150)
        assert page.locator('html').get_attribute('data-theme')=='light'
        assert not errors,errors
        import base64
        for image_name in ('subjects-desktop.png','subjects-narrow.png'):
            print('KHUTWA_SCREENSHOT:'+image_name+':'+base64.b64encode((OUT/image_name).read_bytes()).decode(),flush=True)
        browser.close()
    except Exception:
        import base64
        try:
            page.screenshot(path=str(OUT/'failure.png'),full_page=True,animations='disabled')
            print('KHUTWA_SCREENSHOT:failure.png:'+base64.b64encode((OUT/'failure.png').read_bytes()).decode(),flush=True)
        except Exception:pass
        raise
print('PASS: seven views at 1320/768/390px, real completion, theme, daily priorities, draft discard, deletion, Gemini failure, manual subjects/units, reviewed AI import, archived Biology, and reduced motion; screenshots in ui-checks/')
