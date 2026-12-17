"""Fetch Ministry archive HTML and discover real links without executing scripts."""
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, unquote, urlsplit, urlunsplit, quote
from urllib.request import Request, urlopen, build_opener, HTTPCookieProcessor, HTTPSHandler
import hashlib
import json
from portable_ssl import context as ssl_context
import os
import re
import tempfile

from exam_resources import ARCHIVE_URL

MAX_PAGE_BYTES = 8*1024*1024
MAX_PDF_BYTES = 128*1024*1024


class FetchError(ValueError):
    pass


def clean(value):
    return ' '.join(value.split())


def web_url(value, base):
    value = value.strip()
    if not value or value.startswith('#'): return None
    if value.lower().startswith('javascript:'):
        match = re.search(r'(?:window\.)?open\(\s*[\'"]([^\'"]+)[\'"]',value,re.I)
        if not match: return None
        value = match[1]
    try:
        url = urljoin(base,value)
        return url if urlparse(url).scheme in ('http','https') else None
    except ValueError:return None


class ArchiveParser(HTMLParser):
    def __init__(self,base):
        super().__init__(convert_charrefs=True)
        self.base=base;self.links=[];self.text=[];self.title=[]
        self.anchor=None;self.row=None;self.hidden=0;self.in_title=False

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in ('script','style'):
            self.hidden+=1;return
        if self.hidden:return
        if tag=='base' and attrs.get('href'):
            self.base=web_url(attrs['href'],self.base) or self.base
        if tag=='title':self.in_title=True
        if tag in ('p','div','br','tr','li','h1','h2','h3','td'):self.text.append('\n')
        if tag=='tr':self.row={'words':[],'links':[]}
        if tag=='a':
            url=web_url(attrs.get('href',''),self.base)
            if url is None and attrs.get('onclick'):
                match=re.search(r'(?:window\.)?open\(\s*[\'"]([^\'"]+)[\'"]',attrs['onclick'],re.I)
                if match:url=web_url(match[1],self.base)
            self.anchor={'url':url,'words':[],'hint':attrs.get('title',''),
                         'download':attrs.get('download'),'download_attr':'download' in attrs} if url else None
        if tag=='iframe' and attrs.get('src'):
            url=web_url(attrs['src'],self.base)
            if url:self.links.append(dict(url=url,title=attrs.get('title') or 'عرض الملف',context=''))
        if tag in ('embed','object'):
            url=web_url(attrs.get('src') or attrs.get('data',''),self.base)
            if url:self.links.append(dict(url=url,title='ملف مضمّن',context=''))
        if tag=='img' and self.anchor and attrs.get('alt'):
            self.anchor['words'].append(attrs['alt'])

    def handle_data(self,data):
        if self.hidden:return
        if self.in_title:self.title.append(data)
        self.text.append(data)
        if self.anchor:self.anchor['words'].append(data)
        if self.row:self.row['words'].append(data)

    def handle_endtag(self,tag):
        if tag in ('script','style'):
            self.hidden=max(0,self.hidden-1);return
        if self.hidden:return
        if tag=='title':self.in_title=False
        if tag=='a' and self.anchor:
            a=self.anchor
            label=clean(' '.join(a['words'])) or a['hint'] or unquote(Path(urlparse(a['url']).path).name) or 'فتح الرابط'
            link=dict(url=a['url'],title=label,context='',download_name=a['download'],download_attr=a['download_attr'])
            self.links.append(link)
            if self.row:self.row['links'].append(link)
            self.anchor=None
        if tag=='tr' and self.row:
            context=clean(' '.join(self.row['words']))
            for link in self.row['links']:link['context']=context
            self.row=None
        if tag in ('p','div','li','tr','h1','h2','h3'):self.text.append('\n')

    def result(self):
        links=[];seen=set()
        for link in self.links:
            if link['url'] in seen:continue
            seen.add(link['url'])
            title=link['title'];url=link['url']
            pdf=urlparse(url).path.lower().endswith('.pdf') or bool(re.search(r'\.pdf(?:[?&#]|$)',unquote(url),re.I))
            download_hint=pdf or link.get('download_attr',False) or any(word in title.casefold() for word in ('تحميل','تنزيل','download','pdf','نموذج إجابة','أسئلة'))
            links.append({**link,'is_pdf':pdf,'download_hint':download_hint})
        lines=[clean(line) for line in ''.join(self.text).splitlines() if clean(line)]
        return dict(title=clean(' '.join(self.title)) or 'أرشيف زاويتي',text='\n'.join(lines),links=links)


def request(url, opener=None):
    if urlparse(url).scheme not in ('http','https'):
        raise FetchError('رابط الصفحة يجب أن يبدأ بـ https أو http.')
    try:
        parts=urlsplit(url)
        url=urlunsplit((parts.scheme,parts.netloc.encode('idna').decode('ascii'),
                        quote(parts.path,safe="/%:@!$&'()*+,;=-._~"),
                        quote(parts.query,safe="%=&+/:?@!$'()*,;-._~"),''))
        return (opener or urlopen)(Request(url,headers={
            'User-Agent':'KhutwaStudyTimer/2.5 (PDF study resources)',
            'Accept':'text/html,application/pdf;q=0.9,*/*;q=0.5',
            'Accept-Language':'ar,en;q=0.8','Accept-Encoding':'identity'}),timeout=25)
    except HTTPError as exc:
        exc.close()
        raise FetchError('تعذّر جلب الصفحة؛ ردّ الموقع برمز '+str(exc.code)+'. جرّب مجددًا أو افتح الموقع في المتصفح.') from exc
    except (URLError,TimeoutError,OSError) as exc:
        raise FetchError('تعذّر الاتصال بالموقع. تحقق من الإنترنت ثم أعد المحاولة. '+str(getattr(exc,'reason',exc))) from exc


def atomic_text(path,content):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    descriptor,name=tempfile.mkstemp(dir=path.parent,prefix='.archive-',suffix='.tmp')
    try:
        with os.fdopen(descriptor,'w',encoding='utf-8') as output:
            output.write(content)
        os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)


class ArchiveClient:
    def __init__(self,root,opener=None):
        self.root=Path(root)
        self.opener=opener or build_opener(HTTPCookieProcessor(CookieJar()),HTTPSHandler(context=ssl_context())).open

    def cache_path(self,url):
        return self.root/('page-'+hashlib.sha256(url.encode()).hexdigest()+'.json')

    def cached(self,url=ARCHIVE_URL):
        try:
            data=json.loads(self.cache_path(url).read_text())
            if not isinstance(data,dict) or data.get('requested_url')!=url:return None
            if not all(isinstance(data.get(key),str) for key in ('title','text','final_url','fetched_at')):return None
            if not isinstance(data.get('links'),list):return None
            if not all(isinstance(link,dict) and isinstance(link.get('url'),str)
                       and urlparse(link['url']).scheme in ('http','https')
                       and isinstance(link.get('title'),str) for link in data['links']):return None
            return data
        except (OSError,ValueError,AttributeError):return None

    def fetch(self,url=ARCHIVE_URL):
        try:
            with request(url,self.opener) as response:
                body=response.read(MAX_PAGE_BYTES+1)
                if len(body)>MAX_PAGE_BYTES:raise FetchError('حجم الصفحة أكبر من حد العرض؛ افتحها في المتصفح.')
                final=response.geturl()
                if urlparse(final).scheme not in ('http','https'):raise FetchError('الموقع أعاد توجيهًا غير صالح.')
                if body.lstrip().startswith(b'%PDF-'):
                    result=dict(title='ملف PDF',text='هذا الرابط يشير مباشرة إلى PDF.',links=[dict(
                        url=final,title=unquote(Path(urlparse(final).path).name) or 'ملف PDF',context='',is_pdf=True,download_hint=True)])
                else:
                    charset=response.headers.get_content_charset()
                    if not charset:
                        match=re.search(br'charset\s*=\s*[\'"]?([a-zA-Z0-9_-]+)',body[:8192],re.I)
                        charset=match[1].decode('ascii') if match else 'utf-8'
                    try:html=body.decode(charset,errors='replace')
                    except LookupError:html=body.decode('utf-8',errors='replace')
                    parser=ArchiveParser(final);parser.feed(html);parser.close();result=parser.result()
                    if any(word in result['title'].casefold() for word in ('just a moment','access denied','captcha')):
                        raise FetchError('الموقع يطلب تحققًا من المتصفح. افتح الأرشيف في المتصفح ثم أعد المحاولة لاحقًا.')
                    if not result['text'] and not result['links']:raise FetchError('استُقبلت صفحة فارغة من الموقع.')
                result.update(requested_url=url,final_url=final,fetched_at=datetime.now(timezone.utc).isoformat())
                # Keep real content for offline viewing, without discarding old cache on failure.
                atomic_text(self.cache_path(url),json.dumps(result,ensure_ascii=False,indent=2))
                return result
        except (FetchError,):raise
        except (OSError,TimeoutError,ValueError) as exc:
            raise FetchError('لم يكتمل جلب الصفحة: '+str(exc)) from exc

    def download(self,url,library,**details):
        library.root.mkdir(parents=True,exist_ok=True)
        descriptor,name=tempfile.mkstemp(dir=library.root,prefix='.download-',suffix='.pdf')
        try:
            with os.fdopen(descriptor,'wb') as output, request(url,self.opener) as response:
                first=response.read(1024)
                if b'%PDF-' not in first:
                    raise FetchError('هذا الرابط يفتح صفحة أخرى. اختر «جلب الرابط» لعرضها والبحث عن ملف PDF فيها.')
                total=len(first);output.write(first)
                if total>MAX_PDF_BYTES:raise FetchError('الملف كبير جدًا للتنزيل داخل التطبيق؛ افتحه في المتصفح.')
                while chunk:=response.read(1024*1024):
                    total+=len(chunk)
                    if total>MAX_PDF_BYTES:raise FetchError('الملف كبير جدًا للتنزيل داخل التطبيق؛ افتحه في المتصفح.')
                    output.write(chunk)
                final=response.geturl()
            record=library.import_pdf(name,**details)
            return library.set_source(record['id'],final)
        except (FetchError,):raise
        except (OSError,TimeoutError,ValueError) as exc:
            raise FetchError('تعذّر تنزيل PDF: '+str(exc)) from exc
        finally:Path(name).unlink(missing_ok=True)
